# seed_products.py
import asyncio
from app.core.database import async_session_factory
from app.catalog.models import Category, Product
from sqlalchemy.future import select

SAMPLE_DATA = {
        "laptops": ("Laptops", [
        ("MacBook Pro 14 M3", "macbook-pro-14-m3", "Apple M3 laptop for coding and ML", 159900.0, 10, "Apple", {"RAM": "16GB", "CPU": "M3", "Storage": "512GB"}),
        ("ASUS ROG Zephyrus G16", "asus-rog-g16", "Gaming & ML laptop with RTX 4070", 145000.0, 6, "ASUS", {"RAM": "32GB", "GPU": "RTX 4070", "Storage": "1TB"}),
        ("Lenovo IdeaPad Slim 5", "lenovo-ideapad-slim-5", "Budget student & office laptop", 58000.0, 15, "Lenovo", {"RAM": "16GB", "CPU": "Ryzen 7", "Storage": "512GB"}),
        ("HP Victus 15 RTX 4050", "hp-victus-15", "Affordable ML & gaming laptop under 80000", 74990.0, 8, "HP", {"RAM": "16GB", "GPU": "RTX 4050", "Storage": "512GB"}),
        ("Dell Inspiron 14", "dell-inspiron-14", "Lightweight everyday productivity laptop", 52000.0, 12, "Dell", {"RAM": "8GB", "CPU": "Core i5", "Storage": "512GB"}),
    ]),
    "drinkware": ("Drinkware", [
        ("ThermoSteel Vacuum Flask 1L", "thermosteel-flask-1l", "Double-wall insulated stainless steel bottle keeps coffee hot for 12 hours", 1299.0, 25, "Milton", {"Capacity": "1L", "Material": "Stainless Steel"}),
        ("AeroMug Insulated Travel Cup", "aeromug-travel-cup", "Leak-proof thermal mug for hot beverages on the go", 899.0, 30, "Cello", {"Capacity": "400ml", "Material": "Steel"}),
        ("HydroChill Copper Bottle 750ml", "hydrochill-copper-750", "Pure copper insulated water bottle for cold drinks", 1099.0, 20, "Milton", {"Capacity": "750ml", "Material": "Copper"}),
        ("Ceramic Desk Mug 350ml", "ceramic-desk-mug", "Classic ceramic coffee mug for home and office", 399.0, 40, "Borosil", {"Capacity": "350ml", "Material": "Ceramic"}),
    ]),
    "audio": ("Audio & Accessories", [
        ("Sony WH-1000XM5", "sony-wh-1000xm5", "Wireless noise-cancelling over-ear headphones", 26990.0, 12, "Sony", {"Type": "Over-Ear", "ANC": "Yes"}),
        ("Apple AirPods Pro 2", "airpods-pro-2", "Active noise cancelling wireless earbuds with USB-C", 24900.0, 15, "Apple", {"Type": "In-Ear", "ANC": "Yes"}),
        ("JBL Tune 760NC", "jbl-tune-760nc", "Budget wireless ANC headphones with 35h battery", 5499.0, 22, "JBL", {"Type": "Over-Ear", "ANC": "Yes"}),
        ("HyperX Cloud III Gaming Headset", "hyperx-cloud-3", "Wired gaming headset with DTS Spatial Audio mic", 7990.0, 14, "HyperX", {"Type": "Gaming", "Mic": "Detachable"}),
    ]),
    "peripherals": ("Gaming & Peripherals", [
        ("Keychron K2 Mechanical Keyboard", "keychron-k2", "Wireless hot-swappable mechanical keyboard", 8499.0, 18, "Keychron", {"Switches": "Brown", "Layout": "75%"}),
        ("Logitech G502 Hero Gaming Mouse", "logitech-g502-hero", "High-precision 25K DPI wired gaming mouse", 4295.0, 25, "Logitech", {"DPI": "25600", "Wired": "Yes"}),
        ("Razer DeathAdder Essential", "razer-deathadder", "Ergonomic budget gaming mouse", 1599.0, 30, "Razer", {"DPI": "6400", "Wired": "Yes"}),
        ("Anker USB-C 7-in-1 Hub", "anker-usbc-hub", "HDMI, Ethernet, SD card and USB 3.0 adapter for laptops", 3499.0, 20, "Anker", {"Ports": "7", "Interface": "USB-C"}),
    ]),
    "monitors": ("Monitors", [
        ("LG UltraGear 27 144Hz", "lg-ultragear-27", "27-inch QHD IPS 144Hz gaming monitor", 23990.0, 7, "LG", {"Size": "27 inch", "RefreshRate": "144Hz"}),
        ("Dell S2421HN 24 Full HD", "dell-s2421hn", "24-inch IPS anti-glare office and coding monitor", 10990.0, 11, "Dell", {"Size": "24 inch", "RefreshRate": "75Hz"}),
        ("Samsung Odyssey G5 32 Curved", "samsung-odyssey-g5", "32-inch curved QHD 165Hz gaming monitor", 28500.0, 5, "Samsung", {"Size": "32 inch", "RefreshRate": "165Hz"}),
    ]),
    "phones": ("Mobile Phones", [
        ("Everyday Smartphone 128GB", "everyday-smartphone-128gb", "Unlocked smartphone with a 6.5-inch display", 14999.0, 20, "Northstar", {"Storage": "128GB", "Display": "6.5 inch"}),
        ("Compact Smartphone 256GB", "compact-smartphone-256gb", "Compact 5G smartphone with dual cameras", 24999.0, 12, "Northstar", {"Storage": "256GB", "Connectivity": "5G"}),
        ("Rugged Smartphone 128GB", "rugged-smartphone-128gb", "Water-resistant smartphone for outdoor use", 18999.0, 10, "TrailPeak", {"Storage": "128GB", "WaterResistance": "IP68"}),
    ]),
    "home-kitchen": ("Home & Kitchen", [
        ("Electric Kettle 1.5L", "electric-kettle-15l", "Stainless steel electric kettle with automatic shut-off", 1499.0, 24, "Hearthline", {"Capacity": "1.5L", "Material": "Stainless Steel"}),
        ("Nonstick Frying Pan 24cm", "nonstick-frying-pan-24cm", "Everyday nonstick frying pan with a comfortable handle", 1199.0, 18, "Hearthline", {"Diameter": "24cm", "Material": "Aluminium"}),
        ("Cotton Bath Towel Set", "cotton-bath-towel-set", "Set of two soft cotton bath towels", 999.0, 30, "HomeWeave", {"Material": "Cotton", "Pieces": 2}),
    ]),
    "fashion": ("Clothing & Fashion", [
        ("Cotton Crew Neck T-Shirt", "cotton-crew-neck-tshirt", "Everyday cotton crew neck T-shirt", 599.0, 40, "Everyday Co", {"Material": "Cotton", "Size": "M", "Color": "Navy"}),
        ("Classic Denim Jeans", "classic-denim-jeans", "Straight-fit denim jeans for everyday wear", 1599.0, 25, "Everyday Co", {"Material": "Denim", "Size": "32", "Fit": "Straight"}),
        ("Lightweight Rain Jacket", "lightweight-rain-jacket", "Packable water-resistant jacket", 2299.0, 15, "TrailPeak", {"Size": "L", "Color": "Olive"}),
    ]),
    "footwear": ("Shoes & Footwear", [
        ("Everyday Walking Shoes", "everyday-walking-shoes", "Lightweight walking shoes with cushioned soles", 1999.0, 20, "Stridewell", {"Size": "UK 8", "Color": "Grey"}),
        ("Canvas Low-Top Sneakers", "canvas-low-top-sneakers", "Casual canvas sneakers with rubber soles", 1299.0, 25, "Stridewell", {"Size": "UK 7", "Material": "Canvas"}),
        ("Outdoor Sandals", "outdoor-sandals", "Adjustable sandals for casual outdoor use", 899.0, 18, "TrailPeak", {"Size": "UK 9", "Color": "Black"}),
    ]),
    "books": ("Books", [
        ("The Everyday Cookbook", "the-everyday-cookbook", "A collection of simple recipes for home cooks", 499.0, 30, "Paperleaf", {"Format": "Paperback", "Language": "English"}),
        ("A Beginner's Guide to Gardening", "beginners-guide-to-gardening", "An introduction to growing plants at home", 399.0, 22, "Paperleaf", {"Format": "Paperback", "Language": "English"}),
        ("The Practical Coding Journal", "practical-coding-journal", "A guided notebook for planning programming projects", 349.0, 25, "Paperleaf", {"Format": "Paperback", "Pages": 160}),
    ]),
    "fitness": ("Sports & Fitness", [
        ("Non-Slip Yoga Mat", "non-slip-yoga-mat", "Lightweight exercise mat for yoga and stretching", 899.0, 28, "MoveWell", {"Thickness": "6mm", "Color": "Teal"}),
        ("Resistance Band Set", "resistance-band-set", "Set of resistance bands for home workouts", 699.0, 35, "MoveWell", {"Pieces": 5, "Material": "Latex"}),
        ("Adjustable Jump Rope", "adjustable-jump-rope", "Adjustable skipping rope with comfortable handles", 399.0, 40, "MoveWell", {"Length": "3m", "Adjustable": "Yes"}),
    ]),
    "beauty": ("Beauty & Personal Care", [
        ("Gentle Daily Face Wash", "gentle-daily-face-wash", "Mild face wash for daily cleansing", 299.0, 35, "PureDay", {"Volume": "100ml", "SkinType": "All"}),
        ("Moisturizing Hand Cream", "moisturizing-hand-cream", "Everyday hand cream in a travel-friendly tube", 249.0, 30, "PureDay", {"Volume": "50ml", "Scent": "Unscented"}),
        ("Bamboo Hair Brush", "bamboo-hair-brush", "Detangling hair brush with a bamboo handle", 399.0, 20, "PureDay", {"Material": "Bamboo", "Type": "Paddle"}),
    ]),
    "toys-games": ("Toys & Games", [
        ("Wooden Building Blocks", "wooden-building-blocks", "Colorful wooden blocks for creative play", 799.0, 20, "PlayNest", {"Pieces": 50, "Material": "Wood"}),
        ("Family Strategy Board Game", "family-strategy-board-game", "A family board game for two to four players", 999.0, 16, "PlayNest", {"Players": "2-4", "Age": "8+"}),
        ("Animal Jigsaw Puzzle", "animal-jigsaw-puzzle", "Illustrated animal jigsaw puzzle", 499.0, 24, "PlayNest", {"Pieces": 100, "Age": "6+"}),
    ]),
}

async def seed():
    async with async_session_factory() as db:
        for slug, (name, products) in SAMPLE_DATA.items():
            cat = (await db.execute(select(Category).where(Category.slug == slug))).scalars().first()
            if not cat:
                cat = Category(name=name, slug=slug)
                db.add(cat)
                await db.flush()
            for p_name, p_slug, desc, price, stock, brand, attrs in products:
                exists = (await db.execute(select(Product).where(Product.slug == p_slug))).scalars().first()
                if not exists:
                    db.add(Product(
                        name=p_name, slug=p_slug, description=desc, price=price,
                        stock=stock, brand=brand, attributes=attrs, category_id=cat.id
                    ))
        await db.commit()
    print("✅ Seeded categories and products successfully!")

asyncio.run(seed())
