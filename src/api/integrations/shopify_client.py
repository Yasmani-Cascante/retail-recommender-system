from asyncio.log import logger
import requests
import httpx as _httpx
from typing import List, Dict, Optional
import logging
from base64 import b64encode
import time


# ============================================================================
# httpx SINGLETON compartido para todos los metodos async de ShopifyIntegration
# ============================================================================
# Un unico AsyncClient = un unico pool TCP compartido entre:
#   - get_prices_for_products       (lazy-price por turno)
#   - get_product_context_by_handle (F-01 product context)
#   - _graphql_query y _graphql_query_with_retry (queries genericas)
#
# Por que singleton y no 'async with httpx.AsyncClient()' dentro de cada funcion:
#   - 'async with' crea y destruye el cliente (y su pool TCP) en cada llamada.
#     Cada llamada seria una conexion fria (~10s desde Cloud Run).
#   - El singleton mantiene el pool TCP vivo entre llamadas (~2.3s warm).
#
# Por que httpx y no asyncio.to_thread(requests.post):
#   - asyncio.to_thread no se puede cancelar limpiamente. Cuando asyncio.wait_for
#     dispara, el thread sigue corriendo y deja la conexion en estado indeterminado.
#   - httpx es nativo async: la cancelacion libera correctamente la conexion al
#     pool. La siguiente llamada la reutiliza como warm connection.
#
# Diagnostico confirmado (21/05/2026):
#   cold connection: ~10.5s | warm connection: ~820ms (httpx) vs 10.5s (requests)
# ============================================================================
_shopify_httpx_client: "_httpx.AsyncClient | None" = None


def _get_shopify_httpx_client() -> "_httpx.AsyncClient":
    """Retorna (creando si no existe) el singleton httpx.AsyncClient para Shopify."""
    global _shopify_httpx_client
    if _shopify_httpx_client is None:
        _shopify_httpx_client = _httpx.AsyncClient(
            # connect: handshake TCP/TLS; read: respuesta Shopify warm (~820ms).
            # 12s de margen en read para cubrir variabilidad de red Cloud Run.
            timeout=_httpx.Timeout(connect=5.0, read=12.0, write=5.0, pool=5.0),
            limits=_httpx.Limits(
                max_keepalive_connections=5,
                max_connections=10,
                keepalive_expiry=30.0,  # mantener TCP vivo 30s de inactividad
            ),
        )
    return _shopify_httpx_client

class ShopifyIntegration:
    def __init__(self, shop_url: str, access_token: str):
        self.shop_url = shop_url.rstrip('/').replace('https://', '').replace('http://', '')
        self.access_token = access_token
        self.headers = {
            'X-Shopify-Access-Token': access_token,
            'Content-Type': 'application/json'
        }
        # VERSION DE API: debe coincidir con la configurada en Shopify App.
        # La app esta configurada en 2025-01 (verificado en Shopify Admin).
        self.api_url = f"https://{self.shop_url}/admin/api/2025-01"
        logging.info(f"Initializing Shopify client with:")
        logging.info(f"Shop URL: {self.shop_url}")
        logging.info(f"API URL: {self.api_url}")
        logging.info(f"Access Token: {self.access_token[:4]}...")

    def get_products(self, limit: int = None, offset: int = 0) -> List[Dict]:
        """
        Obtiene productos de Shopify con paginacion y limites especificos.
        
        Args:
            limit (int, optional): Numero maximo de productos a retornar. None para todos.
            offset (int): Numero de productos a saltar (para paginacion).
        
        Returns:
            List[Dict]: Lista de productos paginada
        """
        try:
            all_products = []
            
            # Optimizacion: Si el limite es pequeno, usar directamente
            if limit and limit <= 50:
                url = f"{self.api_url}/products.json?limit={limit}"
                logging.info(f"Using optimized fetch for small limit: {limit}")
            else:
                # Para limites grandes o sin limite, usar paginacion estandar
                url = f"{self.api_url}/products.json?limit=250"
            
            # Manejar offset saltando productos si es necesario
            products_to_skip = offset
            products_collected = 0
            
            # Continuar paginando mientras haya paginas siguientes
            while url:
                logging.info(f"Fetching products from: {url}")
                
                # Realizar la peticion
                response = self._make_request_with_retry(url)
                
                # Extraer los productos de la respuesta
                data = response.json()
                products = data.get('products', [])
                
                if products:
                    logging.info(f"Received {len(products)} products")
                    
                    # Aplicar offset (saltar productos si es necesario)
                    if products_to_skip > 0:
                        if products_to_skip >= len(products):
                            products_to_skip -= len(products)
                            url = self._get_next_page_url(response)
                            continue
                        else:
                            products = products[products_to_skip:]
                            products_to_skip = 0
                    
                    # Aplicar limite si esta especificado
                    if limit is not None:
                        remaining_needed = limit - products_collected
                        if remaining_needed <= 0:
                            break
                        if len(products) > remaining_needed:
                            products = products[:remaining_needed]
                    
                    all_products.extend(products)
                    products_collected += len(products)
                    
                    if limit is not None and products_collected >= limit:
                        logging.info(f"Reached target limit of {limit} products")
                        break
                else:
                    logging.info("No products found in current page")
                    break
                
                url = self._get_next_page_url(response)
            
            logging.info(f"Successfully fetched a total of {len(all_products)} products")
            
            if all_products:
                sample = all_products[0]
                logging.info(f"Sample product: ID={sample.get('id')}, Title={sample.get('title')}")
            
            return all_products
        except Exception as e:
            logging.error(f"Error fetching products: {str(e)}")
            return []
    
    def _get_next_page_url(self, response):
        """Extrae la URL de la siguiente pagina del header Link."""
        if 'Link' not in response.headers:
            return None
        
        links = response.headers['Link'].split(',')
        for link in links:
            if 'rel="next"' in link:
                url = link.split(';')[0].strip().lstrip('<').rstrip('>')
                return url
                
        return None
    
    def _make_request_with_retry(self, url, max_retries=3, retry_delay=1):
        """Realiza una peticion HTTP con manejo de reintentos y rate limiting."""
        retries = 0
        while retries < max_retries:
            try:
                response = requests.get(url, headers=self.headers)
                
                if response.status_code == 429:
                    retry_after = int(response.headers.get('Retry-After', retry_delay * 2))
                    logging.warning(f"Rate limit reached. Waiting {retry_after} seconds.")
                    time.sleep(retry_after)
                    retries += 1
                    continue
                
                response.raise_for_status()
                return response
                
            except requests.exceptions.RequestException as e:
                retries += 1
                wait_time = retry_delay * (2 ** retries)
                logging.warning(f"Request error: {str(e)}. Retry {retries}/{max_retries} in {wait_time} seconds.")
                
                if retries < max_retries:
                    time.sleep(wait_time)
                else:
                    logging.error(f"Max retries reached. Giving up.")
                    raise
        
        raise Exception(f"Failed to complete request after {max_retries} retries")

    def get_orders_by_customer(self, customer_id: str, limit: int = 50) -> List[Dict]:
        """Obtiene las ordenes de un cliente con paginacion."""
        try:
            all_orders = []
            url = f"{self.api_url}/orders.json?customer_id={customer_id}&status=any&limit=250"
            
            while url and (limit is None or len(all_orders) < limit):
                logging.info(f"Fetching orders for customer {customer_id}")
                response = self._make_request_with_retry(url)
                orders = response.json().get('orders', [])
                
                if orders:
                    if limit is not None and len(all_orders) + len(orders) > limit:
                        all_orders.extend(orders[:limit - len(all_orders)])
                        break
                    else:
                        all_orders.extend(orders)
                    logging.info(f"Fetched {len(orders)} orders, total so far: {len(all_orders)}")
                else:
                    break
                
                url = self._get_next_page_url(response)
            
            return all_orders
            
        except Exception as e:
            logging.error(f"Error fetching orders for customer {customer_id}: {str(e)}")
            return []

    def get_customer_by_id(self, customer_id: str) -> Optional[Dict]:
        """Obtiene un cliente individual por su ID de Shopify.

        Usado por CustomerProfileService para el fetch lazy del perfil.
        Retorna None si el cliente no existe o hay error de red.

        Args:
            customer_id: ID numérico del cliente en Shopify (str o int).

        Returns:
            Dict con datos del cliente (id, email, orders_count, total_spent,
            tags, default_address, created_at) o None si no encontrado.
        """
        try:
            url = f"{self.api_url}/customers/{customer_id}.json"
            logging.info(f"Fetching customer profile for id={customer_id}")
            response = self._make_request_with_retry(url)
            customer = response.json().get("customer")
            if not customer:
                logging.warning(f"Customer {customer_id} not found in Shopify")
                return None
            return customer
        except Exception as e:
            logging.error(f"Error fetching customer {customer_id}: {str(e)}")
            return None

    def get_customers(self, limit: int = 250) -> List[Dict]:
        """Obtiene la lista de clientes de la tienda con paginacion."""
        try:
            all_customers = []
            url = f"{self.api_url}/customers.json?limit=250"
            
            while url and (limit is None or len(all_customers) < limit):
                logging.info(f"Fetching customers")
                response = self._make_request_with_retry(url)
                customers = response.json().get('customers', [])
                
                if customers:
                    if limit is not None and len(all_customers) + len(customers) > limit:
                        all_customers.extend(customers[:limit - len(all_customers)])
                        break
                    else:
                        all_customers.extend(customers)
                    logging.info(f"Fetched {len(customers)} customers, total so far: {len(all_customers)}")
                else:
                    break
                
                url = self._get_next_page_url(response)
            
            return all_customers
            
        except Exception as e:
            logging.error(f"Error fetching customers: {str(e)}")
            return []
            
    def get_product_count(self) -> int:
        """Obtiene el numero total de productos en la tienda."""
        try:
            url = f"{self.api_url}/products/count.json"
            logging.info(f"Fetching product count from: {url}")
            response = self._make_request_with_retry(url)
            count = response.json().get('count', 0)
            logging.info(f"Total product count: {count}")
            return count
        except Exception as e:
            logging.error(f"Error fetching product count: {str(e)}")
            return 0
        

    # ==========================================================================
    # GRAPHQL API SUPPORT
    # ==========================================================================
    
    async def _graphql_query(self, query: str, variables: Dict = None) -> Dict:
        """
        Execute GraphQL query against Shopify Admin API (ASYNC).
        Uses asyncio.to_thread() to run the sync HTTP call in a thread pool.
        """
        import asyncio
        
        url = f"https://{self.shop_url}/admin/api/2025-01/graphql.json"
        payload = {"query": query}
        if variables:
            payload["variables"] = variables
        
        headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.access_token
        }
        
        try:
            _hclient = _get_shopify_httpx_client()
            response = await _hclient.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            
            if "errors" in data:
                error_msgs = [err.get("message", str(err)) for err in data["errors"]]
                raise Exception(f"GraphQL errors: {'; '.join(error_msgs)}")
            
            return data.get("data", {})
            
        except _httpx.TimeoutException:
            logging.error(f"GraphQL query timeout")
            raise Exception("GraphQL query timeout")
        except _httpx.RequestError as e:
            logging.error(f"GraphQL HTTP request failed: {e}")
            raise
        except Exception as e:
            logging.error(f"GraphQL query failed: {e}")
            raise

    async def get_products_with_shopify_prices(
        self,
        limit: int = None
    ) -> List[Dict]:
        """
        Obtiene productos de Shopify REST y los enriquece con precios por mercado
        autorizados por Shopify via Admin GraphQL contextualPricing.

        OPCION A - Multi-mercado (v2.1.0, 28/03/2026):
        ------------------------------------------------
        AI-Shoppings tiene 4 mercados activos confirmados en Shopify Admin:
          - Chile (CL)        -> CLP  (moneda nativa de la tienda)
          - Mexico (MX)       -> MXN
          - Switzerland (CH)  -> CHF
          - International     -> USD  (representante: US)

        La API REST devuelve el precio nativo (CLP). Para los mercados no-CL,
        Shopify calcula el precio en la moneda local usando su propia tasa de
        cambio actualizada. Este metodo obtiene esos precios para todos los
        mercados activos y los almacena en el campo `market_prices` del producto.

        Resultado: el sistema ya no necesita tablas de tasas hardcodeadas.
        Claude, MarketAdapter y ProductCard leen el precio directamente de
        Shopify para el mercado del cliente.

        ARQUITECTURA:
            1. REST /products.json -> lista completa (metadatos, variantes, imagenes)
            2. Admin GraphQL contextualPricing por mercado -> precio en moneda local
            3. Enriquecer cada producto con market_prices: {CL:{...}, CH:{...}, MX:{...}}

        SEGURIDAD DE TIPOS:
            Si GraphQL falla para un lote, se usa el precio REST como fallback.
            El campo `price` nivel-raiz siempre contiene CLP para compatibilidad.

        Args:
            limit: Numero maximo de productos (None = todos)

        Returns:
            Lista de productos enriquecidos con campos:
            - price: float            -- precio en CLP (nivel raiz, compatibilidad)
            - currency: str           -- "CLP" (moneda nativa)
            - market_prices: dict     -- precios por mercado:
                {
                  "CL": {"price": 160000.0, "currency": "CLP"},
                  "CH": {"price": 159.0,    "currency": "CHF"},
                  "MX": {"price": 3200.0,   "currency": "MXN"},
                  "US": {"price": 166.4,    "currency": "USD"}
                }
        """
        import asyncio

        # Mercados activos confirmados en Shopify Admin (28/03/2026).
        # Screenshot: Chile (CL), Switzerland (CH), Mexico (MX), International (27 regiones).
        #
        # MAPEADO de mercados Shopify -> country_code para contextualPricing:
        #   - Chile      -> CL  (moneda nativa CLP)
        #   - switzerland-> CH  (CHF)
        #   - Mexico     -> MX  (MXN)
        #   - International (27 regiones) -> ES como representante europeo (EUR)
        #
        # Por que ES para International?
        #   El mercado "International" cubre 27 regiones con distintas monedas.
        #   ES (Espana/EUR) es el representante logico para clientes europeos,
        #   que es el caso principal observado (cliente suizo ve CHF en storefront).
        #   Switzerland tiene su propio mercado dedicado -> CH/CHF.
        #
        # Actualizar esta lista si se anaden/eliminan mercados en Shopify Admin.
        ACTIVE_MARKETS = [
            {"market_id": "CL", "country_code": "CL"},   # Chile -> CLP (primario)
            {"market_id": "CH", "country_code": "CH"},   # Switzerland -> CHF
            {"market_id": "MX", "country_code": "MX"},   # Mexico -> MXN
            {"market_id": "ES", "country_code": "ES"},   # International/Europa -> EUR
        ]

        # -- PASO 1: Obtener lista de productos via REST ----------------------
        logging.info("[ShopifyPrices] Step 1: Fetching product list via REST...")
        products = self.get_products(limit=limit)

        if not products:
            logging.warning("[ShopifyPrices] No products returned from REST API")
            return []

        logging.info(f"[ShopifyPrices] Retrieved {len(products)} products from REST")

        # FIX (23/09/2026): senal de prioridad -- mientras el rebuild usa la
        # API de Shopify, PASO 4.6 BG (main_unified_redis.py) se pausa en vez
        # de competir por el mismo presupuesto al mismo tiempo. Confirmado
        # con evidencia real (23/09/2026): incluso con el pacing compartido
        # ya coordinando, la contencion genuina hizo que este rebuild
        # sufriera 60 REST fallbacks (vs 0 en aislamiento) y que PASO 4.6 BG
        # tardara casi el doble y sufriera su primer fallo permanente de
        # batch. try/finally garantiza que la senal se libere incluso si
        # algo falla aqui abajo -- de lo contrario PASO 4.6 BG quedaria
        # pausado para siempre.
        from src.api.integrations.shopify_rate_limiter import get_shopify_rebuild_priority
        _rebuild_priority = get_shopify_rebuild_priority()
        _rebuild_priority.mark_rebuild_started()
        try:

            # FIX (22/09/2026): desordenar el orden antes de armar los lotes.
            # Confirmado con datos reales (CSV de 124 productos sin imagen,
            # 22/09/2026): el 72.6% eran AROS y el 15.3% CONJUNTOS FALDAS -- nada
            # aleatorio. Shopify pagina productos en (aprox.) orden de creacion,
            # asi que una coleccion completa cargada de una vez cae en el mismo
            # lote de 30. Si ESE lote se agota en throttling, se pierde una
            # coleccion entera de golpe en vez de perder unidades sueltas
            # repartidas. Desordenar no reduce cuantos productos se pierden, pero
            # reparte la perdida entre tipos en vez de concentrarla -- barato (una
            # linea) y sin downside conocido (el orden de 'products' no se usa
            # para nada mas rio abajo, solo para armar los lotes de aqui).
            import random
            random.shuffle(products)

            # market_price_map[market_id][product_id] = {"price": float, "currency": str}
            market_price_map: Dict[str, Dict[str, Dict]] = {
                m["market_id"]: {} for m in ACTIVE_MARKETS
            }

            # FIX (20/09/2026): image_url_map[product_id] = url de la imagen destacada.
            # Causa raiz de "opm1_visual_sync_no_images_in_catalog" (100% del catalogo
            # sin image_url): confirmado con la documentacion oficial de Shopify que
            # el recurso de imagenes de la REST Admin API esta DEPRECADO desde la
            # version 2025-01 (la version que usa este cliente) -- el campo 'images'
            # que _normalize_product_price() (tfidf_recommender.py) intenta leer del
            # producto REST ya no llega de forma confiable. Se resuelve igual que el
            # precio: via GraphQL, en el mismo batch/query, reutilizando el mismo
            # pacing/retry ya validado en produccion (ver bloque de abajo).
            image_url_map: Dict[str, str] = {}

            # -- PASO 2: Consultar precios por mercado via GraphQL ----------------
            #
            # Usamos aliases GraphQL para consultar todos los productos x mercados
            # en una sola query por lote.
            #
            # Formato de query resultante (2 productos, 2 mercados):
            #   query GetMultiMarketPrices {
            #     p0_CL: product(id: "gid://shopify/Product/123") {
            #       contextualPricing(context: {country: CL}) {
            #         priceRange { minVariantPrice { amount currencyCode } }
            #       }
            #     }
            #     p0_CH: product(id: "gid://shopify/Product/123") {
            #       contextualPricing(context: {country: CH}) { ... }
            #     }
            #     p1_CL: product(id: "gid://shopify/Product/456") { ... }
            #   }
            #
            # COMPLEJIDAD GraphQL: Shopify limita a ~10.000 puntos/query.
            # Con lotes de 30 productos x 4 mercados: ~600 puntos -> seguro.
            BATCH_SIZE = 30

            graphql_url = f"https://{self.shop_url}/admin/api/2025-01/graphql.json"
            graphql_headers = {
                "Content-Type": "application/json",
                "X-Shopify-Access-Token": self.access_token
            }

            # FIX (19/09/2026): pacing dinamico + retry con backoff para 'Throttled'.
            # Shopify expone en cada respuesta GraphQL extensions.cost.throttleStatus
            # (currentlyAvailable, maximumAvailable, restoreRate) -- el estado REAL
            # del rate limit de esta tienda. Antes de este fix, el loop disparaba los
            # ~102 batches sin pausa y, ante 'Throttled', hacia continue() inmediato
            # -- perpetuaba el throttling en cadena para el resto de la corrida
            # (confirmado en logs de produccion: 2625/3045 productos cayendo a REST
            # fallback tras activar --no-cpu-throttling, que acelero el loop lo
            # suficiente para chocar con el limite real de Shopify).
            # FIX (22/09/2026): el pacing ahora pasa por el limitador de tasa
            # COMPARTIDO (shopify_rate_limiter.py) en vez de variables locales --
            # asi coordina con PASO 4.6 BG (main_unified_redis.py), que corre en
            # el mismo proceso/event loop y compite por el mismo presupuesto de
            # la tienda. Antes, cada uno llevaba su propia cuenta ciega al
            # consumo del otro (ver docstring del modulo para la evidencia real).
            from src.api.integrations.shopify_rate_limiter import get_shopify_rate_limiter
            _rate_limiter = get_shopify_rate_limiter()
            _estimated_batch_cost = 600.0    # estimacion inicial (ver comentario
            # original mas arriba: "~600 puntos" por batch de 30 productos x 4
            # mercados); se ajusta con el costo real (actualQueryCost) del primer
            # batch exitoso.
            MAX_THROTTLE_RETRIES = 2

            for batch_start in range(0, len(products), BATCH_SIZE):
                batch = products[batch_start: batch_start + BATCH_SIZE]

                # Construir aliases: p{idx}_{market_id} para cada producto x mercado
                alias_fragments = []
                for idx, product in enumerate(batch):
                    product_id = str(product.get("id", ""))
                    gid = f"gid://shopify/Product/{product_id}"
                    for market in ACTIVE_MARKETS:
                        country = market["country_code"]
                        market_id = market["market_id"]
                        alias_fragments.append(
                            f'p{idx}_{market_id}: product(id: "{gid}") {{\n'
                            f'  contextualPricing(context: {{country: {country}}}) {{\n'
                            f'    priceRange {{ minVariantPrice {{ amount currencyCode }} }}\n'
                            f'  }}\n'
                            f'}}'
                        )
                    # FIX (20/09/2026): un alias mas por PRODUCTO (no por mercado --
                    # la imagen no depende del mercado), pidiendo featuredImage: el
                    # reemplazo GraphQL del campo REST 'images' deprecado. Costo
                    # marginal: +1 alias por producto (30 por batch de 30), no +120
                    # como seria repetirlo por cada uno de los 4 mercados.
                    alias_fragments.append(
                        f'img{idx}: product(id: "{gid}") {{\n'
                        f'  featuredImage {{ url }}\n'
                        f'}}'
                    )

                bulk_query = "query GetMultiMarketPrices {\n" + "\n".join(alias_fragments) + "\n}"

                # FIX (22/09/2026): pacing dinamico via el limitador COMPARTIDO --
                # ve el consumo real de AMBOS procesos (este y PASO 4.6 BG), no
                # solo el propio.
                await _rate_limiter.wait_for_budget(
                    _estimated_batch_cost, caller="TFIDF-rebuild-precios"
                )

                retry_count = 0

                while True:
                    try:
                        response = await asyncio.to_thread(
                            requests.post,
                            graphql_url,
                            json={"query": bulk_query},
                            headers=graphql_headers,
                            timeout=45  # mas tiempo por query mas grande
                        )
                        response.raise_for_status()
                        data = response.json()

                        # FIX (22/09/2026): reportar el throttleStatus real al
                        # limitador COMPARTIDO -- para pacing de los PROXIMOS
                        # batches de este proceso Y del otro (PASO 4.6 BG).
                        cost_ext = data.get("extensions", {}).get("cost", {})
                        throttle_status = cost_ext.get("throttleStatus", {})
                        await _rate_limiter.report_response(
                            throttle_status, caller="TFIDF-rebuild-precios"
                        )
                        actual_cost = cost_ext.get("actualQueryCost")
                        if actual_cost:
                            _estimated_batch_cost = float(actual_cost)

                        if "errors" in data:
                            error_msgs = [e.get("message", str(e)) for e in data["errors"]]
                            is_throttled = any("throttl" in m.lower() for m in error_msgs)

                            if is_throttled and retry_count < MAX_THROTTLE_RETRIES:
                                retry_count += 1
                                logging.warning(
                                    f"[ShopifyPrices] Batch {batch_start} throttled, "
                                    f"reintento {retry_count}/{MAX_THROTTLE_RETRIES} "
                                    f"(esperando via limitador compartido)"
                                )
                                await _rate_limiter.wait_for_budget(
                                    _estimated_batch_cost,
                                    caller="TFIDF-rebuild-precios (reintento)",
                                )
                                continue  # reintenta el MISMO batch

                            logging.error(
                                f"[ShopifyPrices] GraphQL errors in batch {batch_start}: {error_msgs}"
                            )
                            break  # agoto reintentos o error no-throttle -> fallback REST para este lote

                        response_data = data.get("data", {})

                        # Parsear aliases del lote
                        for idx, product in enumerate(batch):
                            product_id = str(product.get("id", ""))
                            for market in ACTIVE_MARKETS:
                                market_id = market["market_id"]
                                alias_key = f"p{idx}_{market_id}"
                                product_node = response_data.get(alias_key)
                                if not product_node:
                                    continue

                                contextual = product_node.get("contextualPricing", {})
                                min_price = (
                                    contextual
                                    .get("priceRange", {})
                                    .get("minVariantPrice", {})
                                )
                                amount_str = min_price.get("amount", "0")
                                currency_code = min_price.get("currencyCode", "")

                                try:
                                    amount_float = float(amount_str)
                                except (TypeError, ValueError):
                                    amount_float = 0.0

                                if amount_float > 0 and currency_code:
                                    market_price_map[market_id][product_id] = {
                                        "price": amount_float,
                                        "currency": currency_code
                                    }

                            # FIX (20/09/2026): parsear el alias de imagen (uno por
                            # producto, no por mercado -- ver construccion del query
                            # arriba). Nivel de indentacion: dentro del for idx/product,
                            # fuera del for market -- se ejecuta una vez por producto.
                            img_node = response_data.get(f"img{idx}")
                            if img_node:
                                featured = img_node.get("featuredImage") or {}
                                img_url = featured.get("url")
                                if img_url:
                                    image_url_map[product_id] = img_url

                        resolved = sum(len(v) for v in market_price_map.values())
                        logging.info(
                            f"[ShopifyPrices] Batch {batch_start}-{batch_start+len(batch)}: "
                            f"{resolved} market-prices resolved total"
                        )
                        break  # batch resuelto con exito

                    except Exception as batch_err:
                        logging.error(
                            f"[ShopifyPrices] Batch {batch_start} error: {batch_err}",
                            exc_info=True
                        )
                        # Continuar con el siguiente lote; precio REST sera el fallback
                        break

            # -- PASO 2.5: Backfill de imagenes para productos que quedaron sin ---
            # FIX (22/09/2026): pasada secundaria, mas liviana, SOLO para imagen
            # (el precio ya tiene su propio fallback REST en el Paso 3 de abajo).
            # Motivo: confirmado con datos reales (CSV de 124 sin imagen) que las
            # perdidas se concentran en pocos lotes (ver comentario del shuffle,
            # arriba) -- una pasada corta, disparada DESPUES de que el loop
            # principal ya absorbio la rafaga de throttling inicial (el cupo de
            # la tienda suele estar mas repuesto para este punto), recupera la
            # mayoria sin alargar mucho la sincronizacion diaria. Deliberadamente
            # menos agresiva que el loop principal (1 solo reintento, espera fija
            # de 5s en vez de pacing dinamico) -- si el cupo sigue agotado, se
            # acepta el residuo en vez de insistir y alargar el job todavia mas.
            products_missing_image = [
                p for p in products
                if str(p.get("id", "")) not in image_url_map
            ]
            if products_missing_image:
                _images_before_backfill = len(image_url_map)
                logging.info(
                    f"[ShopifyPrices] Backfill de imagenes: "
                    f"{len(products_missing_image)} productos sin imagen tras el "
                    f"lote principal -- reintentando en una pasada separada"
                )
                for bf_start in range(0, len(products_missing_image), BATCH_SIZE):
                    bf_batch = products_missing_image[bf_start: bf_start + BATCH_SIZE]
                    bf_alias_fragments = []
                    for bf_idx, bf_product in enumerate(bf_batch):
                        bf_gid = f"gid://shopify/Product/{bf_product.get('id', '')}"
                        bf_alias_fragments.append(
                            f'img{bf_idx}: product(id: "{bf_gid}") {{\n'
                            f'  featuredImage {{ url }}\n'
                            f'}}'
                        )
                    bf_query = "query BackfillImages {\n" + "\n".join(bf_alias_fragments) + "\n}"

                    bf_retry = 0
                    # FIX (22/09/2026): pacing via el limitador compartido antes de
                    # disparar cada batch del backfill tambien -- costo estimado mas
                    # bajo que el batch principal (~200 puntos: 30 aliases de un solo
                    # campo featuredImage, sin contextualPricing x4 mercados).
                    await _rate_limiter.wait_for_budget(
                        200.0, caller="TFIDF-rebuild-backfill-imagenes"
                    )
                    while True:
                        try:
                            bf_response = await asyncio.to_thread(
                                requests.post,
                                graphql_url,
                                json={"query": bf_query},
                                headers=graphql_headers,
                                timeout=45
                            )
                            bf_response.raise_for_status()
                            bf_data = bf_response.json()

                            bf_cost_ext = bf_data.get("extensions", {}).get("cost", {})
                            await _rate_limiter.report_response(
                                bf_cost_ext.get("throttleStatus", {}),
                                caller="TFIDF-rebuild-backfill-imagenes",
                            )

                            if "errors" in bf_data:
                                bf_msgs = [e.get("message", str(e)) for e in bf_data["errors"]]
                                bf_is_throttled = any("throttl" in m.lower() for m in bf_msgs)
                                if bf_is_throttled and bf_retry < 1:
                                    bf_retry += 1
                                    await _rate_limiter.wait_for_budget(
                                        200.0,
                                        caller="TFIDF-rebuild-backfill-imagenes (reintento)",
                                    )
                                    continue
                                logging.warning(
                                    f"[ShopifyPrices] Backfill batch {bf_start} error: {bf_msgs}"
                                )
                                break

                            bf_response_data = bf_data.get("data", {})
                            for bf_idx, bf_product in enumerate(bf_batch):
                                bf_pid = str(bf_product.get("id", ""))
                                bf_node = bf_response_data.get(f"img{bf_idx}")
                                if bf_node:
                                    bf_featured = bf_node.get("featuredImage") or {}
                                    bf_url = bf_featured.get("url")
                                    if bf_url:
                                        image_url_map[bf_pid] = bf_url
                            break

                        except Exception as bf_err:
                            logging.warning(
                                f"[ShopifyPrices] Backfill batch {bf_start} exception: {bf_err}"
                            )
                            break

                logging.info(
                    f"[ShopifyPrices] Backfill de imagenes completado: "
                    f"{len(image_url_map) - _images_before_backfill}/"
                    f"{len(products_missing_image)} recuperadas -- "
                    f"{len(image_url_map)}/{len(products)} con imagen en total"
                )

            # -- PASO 3: Enriquecer productos con precios multi-mercado -----------
            enriched_products = []
            fallback_count = 0

            for product in products:
                product_id = str(product.get("id", ""))

                # Construir dict market_prices para este producto
                market_prices = {}
                for market in ACTIVE_MARKETS:
                    market_id = market["market_id"]
                    price_data = market_price_map[market_id].get(product_id)
                    if price_data:
                        market_prices[market_id] = price_data

                # Precio "principal" del catalogo: siempre CLP (moneda nativa).
                # Si no tenemos precio CL de GraphQL, extraemos de REST (fallback).
                if "CL" in market_prices:
                    native_price = market_prices["CL"]["price"]
                    native_currency = market_prices["CL"]["currency"]
                else:
                    # Fallback REST: extraer desde variants[0].price
                    fallback_count += 1
                    variants = product.get("variants") or []
                    native_price = 0.0
                    native_currency = "CLP"
                    if variants:
                        try:
                            native_price = float(variants[0].get("price") or "0")
                        except (TypeError, ValueError):
                            native_price = 0.0
                    # Asegurar que CL siempre existe en market_prices
                    market_prices["CL"] = {"price": native_price, "currency": native_currency}

                # FIX (20/09/2026): image_url via GraphQL featuredImage -- el
                # reemplazo del campo REST 'images' deprecado desde API 2025-01.
                # Solo se agrega si GraphQL efectivamente devolvio una URL; si no,
                # el producto se queda sin 'image_url' a este nivel y
                # _normalize_product_price() (tfidf_recommender.py) intenta su
                # propio fallback a product['images'] como red de seguridad final
                # (aunque ya sabemos que ese campo no es confiable en esta version
                # de API -- se deja como esta por si Shopify lo repara mas adelante).
                image_url = image_url_map.get(product_id)

                enriched_products.append({
                    **product,
                    # -- Precio nativo nivel-raiz (compatibilidad hacia atras) ----
                    # Codigo que no conoce market_prices sigue funcionando igual.
                    "price": native_price,
                    "currency": native_currency,
                    # -- Precios multi-mercado autorizados por Shopify -------------
                    # Consumidos por:
                    #   - mcp_personalization_engine._build_advanced_personalization_prompt()
                    #   - MarketAdapter._adapt_currency()
                    #   - sanitize_rec_for_frontend() (a traves del adapter)
                    "market_prices": market_prices,
                    # -- Imagen destacada via GraphQL (reemplaza REST deprecado) --
                    **({"image_url": image_url} if image_url else {}),
                })

            images_resolved = len(image_url_map)
            logging.info(
                f"[ShopifyPrices] Enrichment complete: "
                f"{len(enriched_products)} products | "
                f"GraphQL: CL={len(market_price_map.get('CL', {}))}, "
                f"CH={len(market_price_map.get('CH', {}))}, "
                f"MX={len(market_price_map.get('MX', {}))}, "
                f"ES={len(market_price_map.get('ES', {}))} | "
                f"REST fallbacks: {fallback_count} | "
                f"images resolved: {images_resolved}/{len(enriched_products)}"
            )

            return enriched_products
        finally:
            _rebuild_priority.mark_rebuild_finished()

    async def get_prices_for_products(
        self,
        product_ids: List[str],
        markets: List[str] = None
    ) -> Dict[str, Dict[str, Dict]]:
        """
        Obtiene precios multi-mercado para un conjunto pequeno de productos
        via una unica query GraphQL con aliases.

        Disenado para la resolucion lazy de precios: en lugar de pre-calcular
        todo el catalogo al startup (3.062 productos x 4 mercados = 9 minutos),
        esta funcion consulta solo los N productos que se van a mostrar en el
        turno conversacional actual (tipicamente 3-5 productos x 4 mercados
        = 20 aliases), en paralelo con la llamada a Claude.

        La query usa exactamente el mismo patron de aliases que
        get_products_with_shopify_prices(), pero para N productos en lugar
        de batches del catalogo completo.

        Args:
            product_ids: IDs de Shopify (strings, ej. ["9978700071221", ...])
                         Maximo recomendado: 10 productos (40 aliases con 4 mercados).
            markets:     Lista de market_ids a consultar.
                         Default: los 4 mercados activos ["CL", "CH", "MX", "ES"].

        Returns:
            Dict con estructura:
            {
                "9978700071221": {
                    "CL": {"price": 160000.0, "currency": "CLP"},
                    "CH": {"price": 26.0,     "currency": "CHF"},
                    "MX": {"price": 3200.0,   "currency": "MXN"},
                    "ES": {"price": 159.0,    "currency": "EUR"},
                },
                ...
            }
            Productos sin precio retornan un dict vacio para ese market_id.
            Si la query falla completamente, retorna {} para todos los productos.
        """
        import asyncio

        if not product_ids:
            return {}

        # Mercados por defecto: los 4 activos en Shopify Admin (AI-Shoppings)
        ACTIVE_MARKETS = [
            {"market_id": m, "country_code": m}
            for m in (markets or ["CL", "CH", "MX", "ES"])
        ]

        gql_url = f"https://{self.shop_url}/admin/api/2025-01/graphql.json"
        gql_headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.access_token,
        }

        # Construir query GraphQL con un alias por (producto, mercado).
        # Formato: p{idx}_{market_id}: product(id: "gid://...") { contextualPricing ... }
        # Con 5 productos x 4 mercados = 20 aliases — muy por debajo del
        # limite de Shopify Admin GraphQL (1000 puntos de coste por request).
        alias_fragments = []
        for idx, pid in enumerate(product_ids):
            gid = f"gid://shopify/Product/{pid}"
            for market in ACTIVE_MARKETS:
                alias_fragments.append(
                    f'p{idx}_{market["market_id"]}: product(id: "{gid}") {{\n'
                    f'  contextualPricing(context: {{country: {market["country_code"]}}}) {{\n'
                    f'    priceRange {{ minVariantPrice {{ amount currencyCode }} }}\n'
                    f'  }}\n'
                    f'}}'
                )

        bulk_query = (
            "query GetPricesForTurn {\n"
            + "\n".join(alias_fragments)
            + "\n}"
        )

        try:
            # httpx singleton: mantiene el pool TCP entre llamadas.
            # Cuando asyncio.wait_for cancela a los 5s, httpx libera la conexion
            # correctamente. La siguiente llamada reutiliza el pool warm (~2.3s).
            # Con asyncio.to_thread(requests.post) el thread seguia corriendo
            # tras la cancelacion, dejando el pool en estado indeterminado.
            _hclient = _get_shopify_httpx_client()
            response = await _hclient.post(
                gql_url,
                json={"query": bulk_query},
                headers=gql_headers,
            )
            response.raise_for_status()
            resp_data = response.json()

            if "errors" in resp_data:
                err_msgs = [e.get("message", str(e)) for e in resp_data["errors"]]
                logging.warning(
                    f"[get_prices_for_products] GraphQL errors: {err_msgs}"
                )
                return {}

            graph_data = resp_data.get("data", {})

            # Parsear aliases y construir el dict de resultado
            result: Dict[str, Dict[str, Dict]] = {pid: {} for pid in product_ids}

            for idx, pid in enumerate(product_ids):
                for market in ACTIVE_MARKETS:
                    mid = market["market_id"]
                    node = graph_data.get(f"p{idx}_{mid}")
                    if not node:
                        continue
                    min_price = (
                        node.get("contextualPricing", {})
                        .get("priceRange", {})
                        .get("minVariantPrice", {})
                    )
                    try:
                        amt = float(min_price.get("amount", "0"))
                    except (TypeError, ValueError):
                        amt = 0.0
                    cur = min_price.get("currencyCode", "")
                    if amt > 0 and cur:
                        result[pid][mid] = {"price": amt, "currency": cur}

            logging.info(
                f"[get_prices_for_products] OK: "
                f"{len(product_ids)} productos x {len(ACTIVE_MARKETS)} mercados"
            )
            return result

        except Exception as e:
            logging.warning(
                f"[get_prices_for_products] Fallo: {e}. "
                f"_format_price_for_market usara CLP_RATES como fallback."
            )
            return {}


# ==========================================================================
# F-01: PRODUCT CONTEXT BY HANDLE
# ==========================================================================

    async def get_product_context_by_handle(
        self,
        handle: str,
    ) -> "dict | None":
        """
        Obtiene metadatos de un producto a partir de su handle de URL.

        Por qué handle y no ID numérico:
            El widget extrae el product_id de la URL /products/{handle},
            entregando un string como "camisa-azul". El endpoint REST
            /products/{id}.json requiere el ID numérico (ej. 9978700071221).
            Este método resuelve la conversión en un solo fetch usando
            /products.json?handle={handle}, que acepta el slug y retorna
            el producto completo incluyendo su ID numérico.

        Flujo:
            1. GET /products.json?handle={handle}  → producto + ID numérico
            2. GET /collections.json?product_id={id} → colecciones del producto
            3. Combinar en dict normalizado y retornar

        Implementación async:
            Usa asyncio.to_thread() para envolver las llamadas síncronas
            de requests en el thread pool de asyncio, igual que el patrón
            establecido en _graphql_query(). Esto garantiza que el event
            loop no se bloquea durante las llamadas HTTP a Shopify.

        Args:
            handle: Slug del producto extraído de la URL
                    (ej. "camisa-azul" de /products/camisa-azul).
                    Debe estar ya normalizado (lowercase, sin slashes).

        Returns:
            Dict normalizado con:
                id, handle, title, product_type, tags (list),
                collections (list[str]), vendor, variants_count
            None si el producto no existe o hay error de red.
        """
        import asyncio

        # ── Paso 1: Obtener producto por handle ───────────────────────────
        # /products.json?handle= devuelve una lista de 0-1 elementos.
        # Pedimos solo los campos que necesita el prompt de upsell:
        #   id           → para el segundo fetch de colecciones
        #   title        → para mencionarlo en el prompt ("el usuario ve X")
        #   product_type → categoría principal ("Camisas", "Zapatos")
        #   tags         → atributos semánticos ("formal", "algodón")
        #   vendor       → marca del producto
        #   variants     → para contar tallas/opciones disponibles
        #   handle       → para construir URL de vuelta si se necesita
        products_url = (
            f"{self.api_url}/products.json"
            f"?handle={handle}&fields=id,title,product_type,tags,vendor,variants,handle"
        )
        try:
            # httpx nativo async: cancela limpiamente, mantiene pool TCP warm.
            # La causa del product_context_fetch_timeout (10s con F-01) era
            # asyncio.to_thread(_make_request_with_retry): el thread no se
            # cancelaba limpiamente, forzando esperar el socket timeout completo.
            _hclient = _get_shopify_httpx_client()
            response = await _hclient.get(products_url, headers=self.headers)
            response.raise_for_status()
            products_data = response.json().get("products", [])
        except Exception as e:
            logging.warning(
                f"[get_product_context_by_handle] "
                f"GET /products.json?handle={handle} failed: {e}"
            )
            return None

        if not products_data:
            # Handle no encontrado — puede ocurrir si el producto fue
            # archivado o si el widget envió un handle de una página
            # que no es de producto (ej. colección o blog).
            logging.info(
                f"[get_product_context_by_handle] "
                f"No product found for handle='{handle}'"
            )
            return None

        product = products_data[0]
        product_id = product.get("id")

        # Parsear tags: Shopify los retorna como string CSV separado por comas.
        # ej. "formal, manga larga, algodón" → ["formal", "manga larga", "algodón"]
        # Algunos endpoints retornan lista ya parseada — manejamos ambos casos.
        raw_tags = product.get("tags", "")
        tags: list = (
            [t.strip() for t in raw_tags.split(",") if t.strip()]
            if isinstance(raw_tags, str)
            else list(raw_tags)
        )

        # Contar variantes disponibles.
        # Útil para el prompt: "disponible en 4 tallas/opciones".
        variants_count = len(product.get("variants", []))

        # ── Paso 2: Obtener colecciones E inventario del producto via GraphQL ──────
        #
        # F-05 (13/04/2026): Query extendida para incluir variantes e inventario.
        #
        # Query anterior (solo colecciones):
        #   GetProductCollections — 1 campo: collections(first: 5)
        #
        # Query nueva (colecciones + inventario) — mismo número de fetches HTTP:
        #   GetProductContextEnriched — 2 campos:
        #     collections(first: 5) → igual que antes
        #     variants(first: 20) → NUEVO: inventoryQuantity + availableForSale
        #
        # Por qué GraphQL y no REST /variants.json:
        #   - REST requiere un fetch separado (2 HTTP calls → 3).
        #   - GraphQL combina colecciones + inventario en una sola llamada.
        #   - El scope read_inventory (verificado activo) da acceso a inventoryQuantity.
        #   - availableForSale cubre inventory_policy="continue" (permite vender sin stock).
        #
        # Degradación graceful:
        #   Si la query falla, variant_inventory={} y stock_alert=None.
        #   El chat continúa sin alerta. Cero errores visibles al usuario.
        collections: list = []
        variant_inventory: dict = {}   # F-05: {"S": 2, "M": 0, "L": 8}
        stock_alert = None              # F-05: None | "low" | "critical"

        if product_id:
            # F-05: query ampliada para incluir variantes con inventario.
            # Mantenemos GetProductContextEnriched para distinguirla de la original
            # en logs de Shopify si en algun momento necesitamos debuggear la query.
            gql_query = """
              query GetProductContextEnriched($id: ID!) {
                product(id: $id) {
                  collections(first: 5) {
                    nodes { title }
                  }
                  variants(first: 20) {
                    nodes {
                      title
                      availableForSale
                      inventoryQuantity
                      selectedOptions { name value }
                    }
                  }
                }
              }
            """
            gql_variables = {"id": f"gid://shopify/Product/{product_id}"}
            try:
                gql_url = f"https://{self.shop_url}/admin/api/2025-01/graphql.json"
                gql_headers = {
                    "Content-Type": "application/json",
                    "X-Shopify-Access-Token": self.access_token,
                }
                _hclient = _get_shopify_httpx_client()
                gql_response = await _hclient.post(
                    gql_url,
                    json={"query": gql_query, "variables": gql_variables},
                    headers=gql_headers,
                )
                gql_response.raise_for_status()
                gql_data = gql_response.json()

                if "errors" in gql_data:
                    logging.warning(
                        f"[get_product_context_by_handle] "
                        f"GraphQL errors product_id={product_id}: "
                        f"{[e.get('message') for e in gql_data['errors']]}"
                    )
                else:
                    product_node = gql_data.get("data", {}).get("product", {})

                    # — Colecciones (sin cambios respecto al comportamiento anterior) —
                    collections = [
                        node["title"]
                        for node in product_node.get("collections", {}).get("nodes", [])
                        if node.get("title")
                    ]

                    # — F-05: Inventario por variante —
                    # Iterar los nodos de variantes y extraer el nombre de talla
                    # y la cantidad disponible.
                    variants_nodes = product_node.get("variants", {}).get("nodes", [])
                    variant_inventory = _build_variant_inventory_map(variants_nodes)

                    # Determinar nivel de alerta a partir del inventario calculado.
                    # _calculate_stock_alert_level() devuelve None si todo tiene
                    # stock normal, "low" si alguna variante tiene 3-5 uds.,
                    # o "critical" si alguna tiene 1-2 uds.
                    stock_alert = _calculate_stock_alert_level(variant_inventory)

                    # F-05 / F-06 (13/04/2026): stock_status es la descripcion completa
                    # del inventario en cuatro valores discretos. Necesario para responder
                    # preguntas de disponibilidad cuando stock_alert=None (stock normal
                    # o agotado), donde la alerta no se activa pero hay que decir algo.
                    #
                    # Valores: "no_data", "out_of_stock", "low", "critical", "available"
                    # Ver _calculate_stock_status() para la especificacion completa.
                    stock_status = _calculate_stock_status(variant_inventory)

                    logging.info(
                        f"[get_product_context_by_handle] "
                        f"Collections+inventory resolved via GraphQL "
                        f"product_id={product_id}: collections={collections} "
                        f"variant_inventory={variant_inventory} stock_alert={stock_alert} "
                        f"stock_status={stock_status}"
                    )

            except Exception as coll_err:
                # Colecciones e inventario son enriquecimiento, no datos criticos.
                # Si GraphQL falla, el chat sigue con product_type y tags como
                # contexto de upsell y sin alerta de stock.
                logging.warning(
                    f"[get_product_context_by_handle] "
                    f"Collections+inventory GraphQL failed for product_id={product_id} "
                    f"(non-critical, continuing without): {coll_err}"
                )

        # ── Paso 3: Construir y retornar el dict normalizado ──────────────────
        # Estructura canónica que MCPPersonalizationEngine espera en
        # mcp_context.current_product_context.
        #
        # F-05 (13/04/2026): Añadidos variant_inventory, stock_alert e
        # inventory_fetched_at. Los tres campos son opcionales para el resto del
        # sistema: si variant_inventory={} y stock_alert=None, el comportamiento
        # es exactamente el mismo que antes de F-05.
        import time as _time
        context = {
            "id":                     str(product_id) if product_id else "",
            "handle":                 handle,
            "title":                  product.get("title", ""),
            "product_type":           product.get("product_type", ""),
            "tags":                   tags,
            "collections":            collections,
            "vendor":                 product.get("vendor", ""),
            "variants_count":         variants_count,
            # F-05: campos de inventario — vacíos/None si GraphQL falló
            "variant_inventory":      variant_inventory,
            "stock_alert":            stock_alert,
            "inventory_fetched_at":   _time.time(),
        }

        logging.info(
            f"[get_product_context_by_handle] OK: "
            f"handle='{handle}' id={context['id']} "
            f"type='{context['product_type']}' "
            f"tags={tags[:3]} collections={collections} "
            f"stock_alert={stock_alert} inventory_variants={list(variant_inventory.keys())}"
        )
        return context


    # ======================================================================
    # R-40: STOCK POR TALLA DE VARIOS PRODUCTOS (respuestas de la rama de productos)
    # ======================================================================

    async def get_products_stock_by_ids(
        self,
        product_ids: "list[str]",
    ) -> "dict[str, dict]":
        """
        Titulo y stock por talla de varios productos en UNA sola consulta GraphQL. NUNCA lanza.

        Uso (R-40, 02-04/12/2026): cuando el cliente pregunta por tallas o disponibilidad, el codigo
        escribe la frase de stock (`core/stock_sentence.py`). Necesita, de cada producto mostrado en
        este turno y en los 3 anteriores (y del producto en contexto), su TITULO (para saber de cual
        habla el cliente: los turnos solo guardan IDs) y su stock por talla. Mismas reglas que F-05:
        `_build_variant_inventory_map` (0 = agotado es un dato; sin dato != 0) y
        `_extract_size_from_variant_title` ("S/M / NARANJO" -> "S/M", "TALLA UNICA / ROJO" -> "TALLA UNICA").

        Coste de la consulta: Shopify limita cada consulta a 1.000 puntos. Con 32 productos y
        `variants(first: 12)` el coste pedido queda por debajo de ~500 (el producto con mas tallas del
        catalogo demo tiene 9: zapatos 35-41,5).

        Args:
            product_ids: IDs numericos de Shopify como texto (hasta 32; el resto se ignora).

        Returns:
            {"9978700071221": {"title": "Mini Vestido Kika Rojo", "inventory": {"S": 0, "M": 3, "L": 6}}, ...}
            `inventory` vacio = Shopify no da dato de inventario (la frase dira "no puedo confirmarlo").
            Un producto que Shopify no devuelve NO aparece. Ante cualquier error devuelve {} y la
            respuesta sale sin frase de stock.
        """
        ids = []
        for pid in product_ids or []:
            pid = str(pid or "").strip()
            if pid.isdigit() and pid not in ids:
                ids.append(pid)
        ids = ids[:32]
        if not ids:
            return {}
        # nodes(ids:) devuelve los productos en el mismo orden; los que no existen vienen como null.
        gql_query = """
          query R40ProductStock($ids: [ID!]!) {
            nodes(ids: $ids) {
              ... on Product {
                id
                title
                variants(first: 12) {
                  nodes { title inventoryQuantity availableForSale }
                }
              }
            }
          }
        """
        try:
            _hclient = _get_shopify_httpx_client()
            response = await _hclient.post(
                f"https://{self.shop_url}/admin/api/2025-01/graphql.json",
                json={"query": gql_query, "variables": {"ids": [f"gid://shopify/Product/{pid}" for pid in ids]}},
                headers={"Content-Type": "application/json", "X-Shopify-Access-Token": self.access_token},
            )
            response.raise_for_status()
            data = response.json()
            if data.get("errors"):
                logging.warning(
                    "[r40_stock] GraphQL errors: %s", [e.get("message") for e in data["errors"]][:3]
                )
                return {}
            result: "dict[str, dict]" = {}
            for node in (data.get("data") or {}).get("nodes") or []:
                if not node or not node.get("id"):
                    continue
                pid = str(node["id"]).rsplit("/", 1)[-1]
                result[pid] = {
                    "title": str(node.get("title") or ""),
                    "inventory": _build_variant_inventory_map((node.get("variants") or {}).get("nodes") or []),
                }
            return result
        except Exception as e:  # red, timeout, JSON... -> respuesta sin frase de stock
            logging.warning("[r40_stock] fetch failed (%s): %s", type(e).__name__, e)
            return {}


# ==========================================================================
# F-05: HELPER FUNCTIONS PARA INVENTARIO Y ALERTAS DE STOCK
# ==========================================================================
#
# Estas funciones viven a nivel de módulo (no como métodos de clase) para que
# puedan ser importadas directamente por kb_contextualizer.py y
# mcp_personalization_engine.py sin necesitar una instancia de ShopifyIntegration.
#
# Uso:
#   from src.api.integrations.shopify_client import _calculate_stock_alert_level


def _extract_size_from_variant_title(title: str) -> str:
    """
    Extrae el nombre de talla/opción del título de una variante de Shopify.

    Shopify genera títulos de variante concatenando los valores de las opciones
    con " / ". Ejemplos comunes en tiendas de moda:
      "M / Negro"       → "M"
      "37 / Beige"      → "37"
      "Único"           → "UNICO"
      "S"               → "S"
      "XL / Azul / Seda" → "XL"

    Si el título no contiene " / ", se asume que es la talla directamente.
    Casos especiales: "Default Title" (Shopify usa esto para productos sin variantes
    configuradas) se retorna como "" para ser ignorado por el caller.

    Args:
        title: Título de la variante tal como viene de la GraphQL API.

    Returns:
        Talla en mayúsculas o "" si no se puede determinar.
    """
    if not title:
        return ""

    # Shopify concatena opciones con " / "; la primera posición suele ser la talla.
    part = title.split(" / ")[0].strip().upper()

    # Shopify genera "DEFAULT TITLE" cuando el producto no tiene opciones (ej. un libro).
    # En ese caso no hay talla que extraer.
    if part == "DEFAULT TITLE":
        return ""

    return part


def _build_variant_inventory_map(variants_nodes: list[dict]) -> dict[str, int]:
    """
    Construye el mapa {talla: qty} a partir de nodos GraphQL de variantes.

    Regla importante para F-05:
    - Si Shopify devuelve `inventoryQuantity=0`, eso es un dato valido y debe
      preservarse para distinguir "agotado" de "sin datos".
    - Si `inventoryQuantity is None` y `availableForSale=False`, NO asumimos 0;
      en ese caso no hay senal confiable de inventario.
    - Si `availableForSale=True`, incluimos la variante aunque qty sea 0 o None
      para cubrir `inventory_policy="continue"`.
    """
    variant_inventory: dict[str, int] = {}

    for v_node in variants_nodes:
        size_key = _extract_size_from_variant_title(v_node.get("title", ""))
        if not size_key:
            continue

        qty_raw = v_node.get("inventoryQuantity")
        available = bool(v_node.get("availableForSale", False))

        # inventoryQuantity=0 es informacion real de Shopify y no debe perderse.
        has_inventory_signal = qty_raw is not None
        if not has_inventory_signal and not available:
            continue

        qty = int(qty_raw or 0)
        variant_inventory[size_key] = qty

    return variant_inventory


# Umbrales de stock. Se definen a nivel de módulo para que los consumidores
# (kb_contextualizer, personalization_engine) puedan importarlos si los necesitan.
_LOW_STOCK_THRESHOLD = 5      # 1–5 unidades → alerta "low"
_CRITICAL_STOCK_THRESHOLD = 2  # 1–2 unidades → alerta "critical"


def _calculate_stock_alert_level(variant_inventory: dict) -> Optional[str]:
    """
    Determina el nivel de alerta de stock basado en el inventario por variante.

    Se evalua el mínimo de stock entre las variantes QUE TIENEN EXISTENCIAS
    (> 0). Esto hace que la alerta refleje la variante con menos inventario
    disponible, que es la que genera urgencia real para el comprador.

    No genera alerta cuando:
      - variant_inventory está vacío (no hay datos de inventario).
      - Todas las variantes tienen stock 0 (producto agotado — es un estado
        diferente que se comunica de otra forma en el chat).
      - El stock mínimo supera _LOW_STOCK_THRESHOLD (no hay urgencia).

    Args:
        variant_inventory: Dict {talla: cantidad}, ej. {"XS": 12, "S": 2, "M": 0}.

    Returns:
        None       → sin alerta (stock normal o sin datos).
        "low"      → al menos una variante tiene 3–5 unidades.
        "critical" → al menos una variante tiene 1–2 unidades.
    """
    if not variant_inventory:
        return None

    # Considerar solo variantes con stock positivo para el cálculo.
    # Una cantidad 0 significa "agotado en esa talla", que es distinto
    # de "quedan pocas unidades".
    in_stock_quantities = [qty for qty in variant_inventory.values() if qty > 0]

    if not in_stock_quantities:
        # Todas las variantes están en 0 (producto completamente agotado).
        # No es una alerta de stock bajo — es stock cero. Sin alerta.
        return None

    min_qty = min(in_stock_quantities)

    if min_qty <= _CRITICAL_STOCK_THRESHOLD:
        return "critical"  # 1–2 unidades — urgencia máxima
    if min_qty <= _LOW_STOCK_THRESHOLD:
        return "low"       # 3–5 unidades — urgencia moderada
    return None            # Stock normal, sin alerta


def _calculate_stock_status(variant_inventory: dict) -> str:
    """
    Calcula el estado de stock global del producto en cuatro valores discretos.

    Esta funcion complementa _calculate_stock_alert_level(): mientras que esa
    funcion solo detecta URGENCIA (None/low/critical), esta funcion describe
    el ESTADO completo del inventario, necesario para responder preguntas de
    disponibilidad en todos los casos.

    Valores retornados:
        "no_data"      → variant_inventory esta vacio: GraphQL no devolvio
                          datos de inventario (ej. producto sin variantes con
                          opciones configuradas). Claude debe responder de
                          forma generica sin afirmar ni negar disponibilidad.
        "out_of_stock" → Todas las variantes tienen qty=0 y availableForSale=False.
                          El producto esta completamente agotado.
        "low"          → Al menos una variante tiene stock 1-5 (alerta baja).
        "critical"     → Al menos una variante tiene stock 1-2 (alerta critica).
        "available"    → Stock normal (min_qty > 5). Sin urgencia, pero disponible.

    La distincion entre "no_data" y "out_of_stock" es importante:
    - "no_data": el sistema no sabe (no presumas agotado ni disponible)
    - "out_of_stock": el sistema SABE que esta agotado (dato confirmado de Shopify)

    Args:
        variant_inventory: Dict {talla: cantidad} (puede estar vacio si GraphQL fallo).

    Returns:
        str: uno de "no_data", "out_of_stock", "low", "critical", "available".
    """
    if not variant_inventory:
        # Sin datos de inventario — no podemos afirmar nada
        return "no_data"

    in_stock_quantities = [qty for qty in variant_inventory.values() if qty > 0]

    if not in_stock_quantities:
        # Todas las variantes con qty=0: producto completamente agotado
        return "out_of_stock"

    min_qty = min(in_stock_quantities)

    if min_qty <= _CRITICAL_STOCK_THRESHOLD:
        return "critical"
    if min_qty <= _LOW_STOCK_THRESHOLD:
        return "low"
    return "available"


# ==========================================================================
# GRAPHQL RETRY LOGIC
# ==========================================================================

async def _graphql_query_with_retry(
    self, 
    query: str, 
    variables: Dict = None,
    max_retries: int = 3,
    retry_delay: float = 1.0
) -> Dict:
    """
    Execute GraphQL query with retry logic for transient network errors.
    
    Retries ONLY for: network timeouts, connection errors, 5xx server errors.
    Does NOT retry for: GraphQL logical errors, 4xx client errors.
    """
    import asyncio
    
    url = f"https://{self.shop_url}/admin/api/2025-01/graphql.json"
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    
    headers = {
        "Content-Type": "application/json",
        "X-Shopify-Access-Token": self.access_token
    }
    
    retries = 0
    _hclient = _get_shopify_httpx_client()
    
    while retries <= max_retries:
        try:
            # httpx nativo async: cancela limpiamente, mantiene pool TCP warm.
            response = await _hclient.post(url, json=payload, headers=headers)
            
            if response.status_code >= 500:
                raise _httpx.HTTPStatusError(
                    f"Shopify server error: {response.status_code}",
                    request=response.request, response=response
                )
            
            response.raise_for_status()
            data = response.json()
            
            if "errors" in data:
                error_msgs = [err.get("message", str(err)) for err in data["errors"]]
                raise Exception(f"GraphQL errors: {'; '.join(error_msgs)}")
            
            return data.get("data", {})
            
        except _httpx.TimeoutException as e:
            retries += 1
            if retries <= max_retries:
                wait_time = retry_delay * (2 ** (retries - 1))
                logger.warning(f"GraphQL timeout. Retry {retries}/{max_retries} in {wait_time}s. Error: {e}")
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"Max retries ({max_retries}) reached. Giving up.")
                raise
                
        except _httpx.ConnectError as e:
            retries += 1
            if retries <= max_retries:
                wait_time = retry_delay * (2 ** (retries - 1))
                logger.warning(f"GraphQL connection error. Retry {retries}/{max_retries} in {wait_time}s. Error: {e}")
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"Max retries ({max_retries}) reached. Giving up.")
                raise
                
        except _httpx.HTTPStatusError as e:
            if e.response.status_code >= 500 and retries < max_retries:
                retries += 1
                wait_time = retry_delay * (2 ** (retries - 1))
                logger.warning(f"GraphQL server error (retriable). Retry {retries}/{max_retries} in {wait_time}s. Error: {e}")
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"GraphQL request failed (non-retriable): {e}")
                raise
                
        except Exception as e:
            logger.error(f"GraphQL query failed: {e}")
            raise
