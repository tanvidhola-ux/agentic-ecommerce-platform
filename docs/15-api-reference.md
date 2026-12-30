# 15. HTTP API reference

[Guide index](README.md)

Default base URL is http://127.0.0.1:8000/api/v1. App root is GET / (outside prefix), Swagger at /docs, OpenAPI at /api/v1/openapi.json. All endpoints use current routers and Pydantic schemas; Swagger is authoritative for exact validation.

Auth: Public = no token, User = active access token in Authorization: Bearer, Admin = user with is_admin flag. Refresh/logout use the refresh cookie. The auth signup does not grant admin privileges.

## Endpoints

| Method | Path (relative to /api/v1) | Auth | Request / response |
| --- | --- | --- | --- |
| POST | /auth/register | Public | UserCreate email/password -> UserOut (201) |
| POST | /auth/login | Public | OAuth2 form username=email/password -> access token + refresh cookie |
| POST | /auth/refresh | Cookie | refresh_token cookie -> new access token |
| GET | /auth/me | User | UserOut |
| POST | /auth/addresses | User | AddressCreate -> AddressOut (201) |
| GET | /auth/addresses | User | list AddressOut |
| POST | /auth/logout | Cookie optional | revoke present refresh token, clear cookie |
| POST | /auth/logout/all | User | revoke all user's refresh tokens |
| POST | /catalog/categories | Admin | CategoryCreate -> CategoryOut (201) |
| GET | /catalog/categories | Public | list CategoryOut |
| GET | /catalog/categories/{slug} | Public | CategoryDetailOut + products |
| POST | /catalog/products | Admin | ProductCreate -> ProductOut (201) |
| GET | /catalog/products | Public | filters, sort/page/limit -> list ProductOut |
| PUT | /catalog/products/{product_id} | Admin | ProductUpdate (supplied fields) -> ProductOut |
| DELETE | /catalog/products/{product_id} | Admin | no content (204) |
| GET | /catalog/products/{slug} | Public | ProductDetailOut |
| GET | /catalog/semantic-search | Public | q, brand, category_slug, price bounds, stock, limit, min_score -> list SemanticSearchHit |
| GET | /catalog/hybrid-search | Public | same except min_score -> list HybridSearchHit |
| GET | /catalog/reranked-search | Public | same except min_score -> list RerankedSearchHit |
| GET | /orders/cart | User | CartOut (may create empty cart) |
| POST | /orders/cart/items | User | CartItemCreate -> CartOut |
| PUT | /orders/cart/items/{item_id} | User | new_quantity query parameter -> CartOut |
| DELETE | /orders/cart/items/{item_id} | User | CartOut |
| POST | /orders/checkout | User | OrderCreate + Idempotency-Key header -> OrderOut (201) |
| GET | /orders/history | User | list OrderOut owned by user |
| GET | /orders/history/{order_tracking_id} | User | OrderOut owned by user |
| POST | /orders/history/{order_tracking_id}/cancel | User | cancelled or replayed OrderOut |
| PATCH | /orders/admin/{order_tracking_id}/status | Admin | OrderStatusUpdate -> OrderOut |
| GET | /discounts/ | Public | list active DiscountOut |
| POST | /discounts/ | Admin | DiscountCreate -> DiscountOut (201) |
| POST | /ai/chat | User | ChatRequest -> reply (not grounded) |
| POST | /ai/rag | User | ChatRequest -> RAGResponse (product) |
| POST | /ai/document-rag | User | ChatRequest -> DocumentRAGResponse (policy) |

## Practical dev workflow

All example requests are for a disposable local database. Use Swagger "Authorize" with the username/email and password from registration or use returned access token. Do not place actual JWT/refresh cookie in saved docs/screenshots. For admin examples, use an existing authorized development admin; signup creates regular user by default.

### Register and login

POST /auth/register:
```json
{"email":"learner@example.invalid","password":"local-example-password"}
```

POST /auth/login sends application/x-www-form-urlencoded:
```text
username=learner@example.invalid&password=local-example-password
```

Refresh cookie valid seven days while access token effective ten minutes. Refresh via cookie or login again if needed. POST /auth/addresses:
```json
{"full_name":"Demo User","phone_number":"0000000000","street_address":"10 Example Road","city":"Demo City","state":"Demo State","postal_code":"000000","country":"India","is_default":true}
```

### Catalog

POST /catalog/categories (admin):
```json
{"name":"Practice Laptops","slug":"practice-laptops"}
```
Use returned category ID in POST /catalog/products:
```json
{"name":"Demo Notebook","slug":"demo-notebook","description":"Laptop for coding","brand":"Demo","price":52000,"stock":3,"is_available":true,"attributes":{"RAM":"16GB"},"category_id":1}
```
Replace example category_id with actual ID. ProductCreate validates slug and price/stock; ProductUpdate supports a subset of editable fields. GET /catalog/products?category_slug=practice-laptops&max_price=60000&attr_key=RAM&attr_value=16GB. Regular listing defaults to page=1, limit=10, in_stock_only=false. AI searches default limit=5 and stock only=true, range 1..50. See [catalog](backend/05-catalog.md) and [search](ai/11-product-search.md).

### Cart, discount, checkout

POST /discounts/ (admin):
```json
{"code":"DEMO10","discount_type":"percentage","value":10,"max_cap":500,"min_order_amount":1000,"max_uses":10}
```

POST /orders/cart/items (user):
```json
{"product_id":1,"quantity":1}
```
Use real product ID. PUT /orders/cart/items/{item_id}?new_quantity=2, where item_id is cart item ID, not product ID. POST /orders/checkout, include header Idempotency-Key: demo-order-001:
```json
{"address_id":1,"payment_method":"cod","coupon_code":"DEMO10"}
```
Use actual owned address. Repeat same request with same idempotency key to verify same order returned; use new key for new intent. Omitting coupon_code picks best offer. All gateways are simulations. To cancel, use returned public order_id as order_tracking_id not internal numeric ID. Admin may patch status e.g. {"new_status":"Shipped"} only for allowed transition.

### AI

Start Ollama, index both collections before testing. Set header Authorization: Bearer with your own valid token in Swagger.

POST /ai/rag:
```json
{"message":"Recommend an HP laptop under 80000"}
```

POST /ai/document-rag:
```json
{"message":"Can I return a laptop without the original packaging and how long is the refund?"}
```

GET /catalog/hybrid-search?q=RTX%204050&max_price=80000 or semantic-search/reranked-search variants. These search GETs need no generative model.

## Errors to recognize

422 invalid input/schema/header. 401 authentication or refresh failure, 403 authorization or disabled account, 404 missing/unauthorized-by-query resources; 400 domain rule or bad coupon; 402 checkout payment failure; 409 idempotency conflict/in-progress or concurrent cancellation change; 502 unsuccessful refund; 503 AI dependency/index/runtime failure. Some uncaught repository/validation exceptions currently surface as 500; use server logs to debug and normalize errors in future. Do not return raw stack traces or secrets to clients. See [testing](16-testing-evaluation.md).
