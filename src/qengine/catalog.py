"""Generate 100 dummy products: 25 categories x 4 products. Names/brands are fictional.
Every product has its own name and emoji, a category-realistic price range, and its own attribute set
(attributes decide which questions are eligible for chips)."""
import random

PALETTE = ["#cfe3f4", "#f4d6d6", "#e3dcf0", "#f6e1c8", "#d9e8d4", "#dcdcf5", "#f9e0ea", "#d6ecf4", "#fde7c4", "#e8f5e1", "#f7f0c6", "#d4efe6",
           "#f2d9f7", "#ffe0cc", "#dbe7ff", "#e9efd0", "#ffd9e0", "#d7f0f7", "#f0e6d2", "#e2d9f0", "#ffe9a8", "#cde8d0", "#f5d0c5", "#d0e0ff"]

# category -> (tagline, price range in thousand rupiah, [(name, emoji) x4])
CATS = {
    "tumbler": ("Bisa bawa kemana saja", (60, 180), [("Aruna Tumbler Stainless 750ml Anti Tumpah", "🥤"), ("Bumi Botol Minum Olahraga 1L Tritan", "🍶"), ("Kopikita Tumbler Kopi Vacuum 400ml", "🧃"), ("Cakra Tumbler Mobil Cup Holder 600ml", "🧋")]),
    "lunchbag": ("Praktis dibawa", (40, 150), [("Dara Lunch Bag Thermal Kantor", "👜"), ("Eka Tas Bekal Anak Karakter", "🧺"), ("Fajar Lunch Tote Canvas Lipat", "🛍️"), ("Gita Tas Bekal Piknik Jumbo", "🥪")]),
    "glass": ("Aman untuk dapur", (50, 250), [("Hana Wadah Kaca Tahan Oven 7 Pcs", "🍱"), ("Indah Toples Kaca Kedap Udara", "🫙"), ("Jati Lunch Box Kaca Microwave", "🥡"), ("Kirana Wadah MPASI Kaca Set", "🥣")]),
    "dress": ("Adem dipakai", (90, 300), [("Lestari Dress Linen Casual", "👗"), ("Maya Midi Dress Floral Katun", "👚"), ("Nusa Gamis Polos Satin", "👘"), ("Ombak Dress Kerja Rajut", "🥻")]),
    "sneakers": ("Nyaman seharian", (150, 450), [("Pelita Sneakers Putih Unisex", "👟"), ("Rimba Sepatu Lari Ringan Mesh", "🥾"), ("Sakti Sepatu Slip On Kanvas", "👞"), ("Tirta Sepatu Trail Anti Air", "🩰")]),
    "tws": ("Suara jernih", (80, 500), [("Ufuk TWS Gaming Low Latency", "🎧"), ("Vega Earbuds ANC Pro", "🎶"), ("Wira Headset Bluetooth Bass", "🔊"), ("Yoga Neckband Sport Bluetooth", "🎙️")]),
    "skincare": ("Rutin harian", (30, 200), [("Zahra Serum Vitamin C 20ml", "🧴"), ("Alam Sunscreen Gel SPF50", "☀️"), ("Bening Facial Wash Gentle", "🧼"), ("Cantik Moisturizer Ceramide", "💧")]),
    "phonecase": ("Pas di tangan", (25, 150), [("Dewa Case Anti Crack iPhone", "📱"), ("Elok Soft Case Silikon Samsung", "🛡️"), ("Fana Case Magsafe Transparan", "🧲"), ("Gema Case Rugged Oppo", "🔋")]),
    "kitchen": ("Masak jadi mudah", (150, 900), [("Harum Air Fryer Digital 3.5L", "🍟"), ("Ikan Blender Portable USB", "🥭"), ("Jaya Rice Cooker Mini 1.2L", "🍚"), ("Kilau Teko Listrik Stainless", "🫖")]),
    "baby": ("Lembut untuk si kecil", (40, 200), [("Lembut Popok Bayi Pants L 30", "🍼"), ("Mungil Tisu Basah Bayi 80s", "🧻"), ("Nyaman Botol Susu Anti Kolik", "🐥"), ("Olive Sabun Bayi Gentle", "🫧")]),
    "kemeja": ("Rapi tanpa ribet", (80, 250), [("Pandu Kemeja Flanel Pria Lengan Panjang", "👔"), ("Raja Kemeja Putih Kerja Slim Fit", "👕"), ("Surya Polo Shirt Katun Pique", "🎽"), ("Tegar Jaket Bomber Pria", "🧥")]),
    "jeans": ("Pas dan nyaman", (120, 350), [("Ulin Celana Jeans Slim Pria", "👖"), ("Vira Celana Pendek Denim Wanita", "🩳"), ("Wangi Celana Chino Stretch", "🧵"), ("Xena Celana Kulot Linen", "🪡")]),
    "hijab": ("Jatuh dan adem", (30, 120), [("Yasmin Hijab Segi Empat Voal", "🧕"), ("Zainab Pashmina Instan Ceruti", "🌸"), ("Amira Bergo Jersey Premium", "🎀"), ("Balqis Pashmina Plisket", "👒")]),
    "ransel": ("Muat banyak", (100, 400), [("Cipta Ransel Laptop Anti Air 15.6", "🎒"), ("Dirga Tas Selempang Pria Waterproof", "💼"), ("Elang Backpack Sekolah Ergonomis", "🧳"), ("Fitri Tas Dompet Mini Wanita", "👛")]),
    "jam": ("Tampil beda", (100, 800), [("Galang Jam Tangan Digital Sport", "⌚"), ("Hadi Jam Tangan Analog Kulit", "🕰️"), ("Indra Smartwatch Fitness Tracker", "⏱️"), ("Jelita Jam Tangan Wanita Rosegold", "⏰")]),
    "makeup": ("Warna yang kamu suka", (30, 180), [("Kemuning Lipstik Matte Velvet", "💄"), ("Laras Cushion Foundation SPF", "💋"), ("Mawar Maskara Waterproof", "👁️"), ("Nila Eyeshadow Palette 12 Warna", "🎨")]),
    "snack": ("Camilan favorit", (15, 80), [("Gurih Keripik Singkong Pedas 250g", "🥔"), ("Manis Cokelat Wafer Box 12 Pcs", "🍫"), ("Renyah Kacang Mete Panggang", "🥜"), ("Sehat Granola Oat Madu 500g", "🌾")]),
    "kopi": ("Mulai hari dengan semangat", (20, 120), [("Pagi Kopi Arabika Gayo 200g", "☕"), ("Senja Kopi Sachet Susu 20 Pcs", "🥛"), ("Teduh Teh Melati Celup 50 Pcs", "🍵"), ("Embun Matcha Latte Instan", "🌿")]),
    "smartphone": ("Performa maksimal", (1500, 6000), [("Orbit Smartphone 8/256GB 5G", "📲"), ("Pasar Smartphone 6/128GB 4G", "🤳"), ("Quasar Tablet 10 Inci 4/64GB", "🖥️"), ("Rasi Smartwatch Anak GPS", "🛰️")]),
    "komputer": ("Kerja makin lancar", (80, 600), [("Satria Mouse Wireless Silent", "🖱️"), ("Taruna Keyboard Mechanical RGB", "⌨️"), ("Utama USB Hub 7 Port", "🔌"), ("Vanda Webcam Full HD", "📷")]),
    "mainan": ("Seru dan mendidik", (50, 400), [("Wira Balok Susun 500 Pcs", "🧱"), ("Xavi Mobil Remote Control", "🚗"), ("Yuda Boneka Beruang 60cm", "🧸"), ("Zaki Puzzle Kayu Edukasi", "🧩")]),
    "olahraga": ("Aktif tiap hari", (60, 1500), [("Arka Matras Yoga Anti Slip", "🧘"), ("Bayu Dumbbell Set 10kg", "🏋️"), ("Cahya Resistance Band Set", "🤸"), ("Dani Sepeda Statis Lipat", "🚴")]),
    "sandal": ("Santai kemana saja", (40, 250), [("Eko Sandal Jepit Anti Licin", "🩴"), ("Fira Sandal Wedges Wanita", "👡"), ("Gani Sepatu Sandal Gunung", "🥿"), ("Hesti Sepatu Heels 5cm", "👠")]),
    "kacamata": ("Gaya dan lindungi mata", (40, 250), [("Ika Kacamata Hitam Polarized", "🕶️"), ("Joko Kacamata Anti Radiasi Blue Light", "👓"), ("Kania Topi Baseball Unisex", "🧢"), ("Lintang Syal Rajut Hangat", "🧣")]),
    "petfood": ("Sayang hewan peliharaan", (25, 350), [("Meong Makanan Kucing Dewasa 1kg", "🐱"), ("Gukguk Makanan Anjing Puppy 1.5kg", "🐶"), ("Nemo Pakan Ikan Hias", "🐠"), ("Hamtaro Pakan Hamster Premium", "🐹")]),
}


def _attrs(cat, i, r):
    b = lambda p=.5: r.random() < p
    c = r.choice
    if cat == "tumbler":
        return dict(material=c(["Stainless 304", "Tritan BPA free", "Stainless 316"]), hot_safe=b(.7), insulated_hours=c([6, 12, 18, 24]) if b(.75) else None,
                    leakproof=b(.7), capacity_ml=c([350, 400, 600, 750, 1000]), cup_holder=b(.6), colors=r.randint(1, 5), warranty_months=c([None, 6, 12]))
    if cat == "lunchbag":
        return dict(material=c(["Polyester", "Canvas", "Oxford"]), boxes=r.randint(1, 3), washable=b(.6), pockets=b(.6), waterproof=b(.5), colors=r.randint(1, 4))
    if cat == "glass":
        return dict(material="Kaca borosilikat", oven_safe=b(.7), microwave_safe=b(.85), baby_safe=b(.5), set_pcs=c([1, 3, 5, 7, 10]), dishwasher_safe=b(.7), colors=1)
    if cat == "dress":
        return dict(size_range=c(["S-XL", "M-XXL", "All Size", "S-L"]), material=c(["Linen", "Katun", "Rayon", "Satin", "Rajut"]), stretch=b(.5), colors=r.randint(2, 6),
                    fit=c(["Longgar", "Standar", "Slim"]), washable=b(.8))
    if cat == "sneakers":
        return dict(size_range=c(["36-40", "39-44", "40-45", "28-35"]), material=c(["Mesh", "Kanvas", "Kulit sintetis", "Knit"]), waterproof=b(.3), anti_slip=b(.8),
                    fit=c(["Standar", "Cenderung kecil", "Cenderung besar"]), colors=r.randint(1, 5))
    if cat == "tws":
        return dict(battery_hours=c([4, 6, 8, 20, 30]), ios_support=b(.85), water_resistant=c(["IPX4", "IPX5", "IPX7", None]), anc=b(.35), warranty_months=c([6, 12, 12, 24]), colors=r.randint(1, 3))
    if cat == "skincare":
        return dict(skin_type=c(["semua jenis", "berminyak", "kering", "sensitif"]), bpom=b(.9), halal=b(.7), volume_ml=c([15, 30, 50, 100]), expiry_months=c([12, 24, 30]), hypoallergenic=b(.5))
    if cat == "phonecase":
        return dict(compat_models=c(["iPhone 12-15", "Samsung A series", "Oppo Reno 8-11", "Xiaomi Redmi Note", "Vivo V series"]), material=c(["Silikon", "TPU", "Polikarbonat", "Kulit PU"]),
                    anti_crack=b(.6), colors=r.randint(1, 6))
    if cat == "kitchen":
        return dict(watt=c([300, 450, 800, 1200, 1500]), capacity_l=c([0.6, 1.2, 2.0, 3.5, 5.0]), warranty_months=c([6, 12, 24]), material=c(["Stainless", "Plastik BPA free", "Keramik"]),
                    dishwasher_safe=b(.4), colors=r.randint(1, 3))
    if cat == "baby":
        return dict(pcs=c([20, 30, 40, 60, 72]), hypoallergenic=b(.7), age_range=c(["0-3 bulan", "3-12 bulan", "1-3 tahun"]), material=c(["Katun organik", "Katun", "Muslin", "Non-woven"]),
                    baby_safe=True, colors=r.randint(1, 3))
    if cat == "kemeja":
        return dict(size_range=c(["S-XXL", "M-XL", "All Size"]), material=c(["Flanel", "Katun", "Rayon", "Katun pique", "Parasut"]), fit=c(["Regular", "Slim", "Oversize"]),
                    stretch=b(.4), washable=b(.9), colors=r.randint(2, 6))
    if cat == "jeans":
        return dict(size_range=c(["28-36", "S-XL", "27-34", "All Size"]), material=c(["Denim", "Chino", "Linen", "Katun twill"]), stretch=b(.7), fit=c(["Slim", "Regular", "Loose"]), colors=r.randint(1, 4))
    if cat == "hijab":
        return dict(material=c(["Voal", "Ceruti", "Jersey", "Plisket"]), colors=r.randint(6, 20), washable=b(.9), dimension_cm=c(["110x110 cm", "75x175 cm", "180x75 cm", "115x115 cm"]))
    if cat == "ransel":
        return dict(material=c(["Polyester", "Nylon", "Kanvas", "Oxford"]), waterproof=b(.7), capacity_l=c([12, 20, 25, 30, 35]), pockets=b(.9), colors=r.randint(1, 5),
                    laptop_inch=c([14, 15.6, 16, None]))
    if cat == "jam":
        return dict(water_resistant=c(["3 ATM", "5 ATM", "IP67", "10 ATM"]), battery_hours=c([48, 120, 240, 720, None]), material=c(["Stainless", "Kulit", "Silikon", "Resin"]),
                    colors=r.randint(1, 5), warranty_months=c([6, 12, 24]))
    if cat == "makeup":
        return dict(bpom=b(.95), halal=b(.8), colors=r.randint(4, 24), longwear_hours=c([4, 6, 8, 12]), expiry_months=c([24, 30, 36]), skin_type=c(["semua jenis", "berminyak", "kering"]))
    if cat == "snack":
        return dict(halal=True, bpom=b(.9), expiry_months=c([3, 6, 9, 12]), pcs=c([1, 6, 12, 24]), flavors=c(["Original, Pedas, BBQ", "Cokelat, Keju", "Original, Madu", "Balado, Original"]), weight_g=c([150, 250, 500]))
    if cat == "kopi":
        return dict(halal=True, bpom=b(.9), expiry_months=c([6, 12, 18]), pcs=c([1, 10, 20, 50]), flavors=c(["Original, Hazelnut", "Susu, Vanilla", "Melati, Original", "Matcha, Kopi"]), weight_g=c([200, 250, 400]))
    if cat == "smartphone":
        return dict(storage_gb=c([64, 128, 256, 512]), battery_hours=c([20, 28, 36, 48]), water_resistant=c(["IP54", "IP68", None]), warranty_months=c([12, 12, 24]), colors=r.randint(2, 5))
    if cat == "komputer":
        return dict(compat_models=c(["Windows, macOS", "Windows, macOS, Linux", "Windows 10/11"]), battery_hours=c([None, 120, 480]), warranty_months=c([6, 12, 24]), colors=r.randint(1, 3),
                    weight_g=c([80, 450, 950]))
    if cat == "mainan":
        return dict(age_range=c(["3+ tahun", "5+ tahun", "8+ tahun", "0+ tahun"]), material=c(["ABS plastik", "Kayu", "Kain plush"]), pcs=c([1, 50, 100, 500]), dimension_cm=c(["30x20x10 cm", "60 cm", "25x25 cm"]),
                    colors=r.randint(1, 4))
    if cat == "olahraga":
        return dict(material=c(["TPE", "Besi cor", "Karet latex", "Baja"]), anti_slip=b(.8), weight_g=c([900, 1500, 5000, 10000]), dimension_cm=c(["183x61 cm", "40x40 cm", "120 cm", "90x50x110 cm"]),
                    colors=r.randint(1, 4), washable=b(.5))
    if cat == "sandal":
        return dict(size_range=c(["36-40", "38-43", "39-44"]), material=c(["Karet", "Kulit sintetis", "EVA", "Kanvas"]), waterproof=b(.6), anti_slip=b(.85), fit=c(["Standar", "Cenderung kecil", "Cenderung besar"]),
                    colors=r.randint(1, 5))
    if cat == "kacamata":
        return dict(material=c(["Acetate", "Logam", "Plastik TR90", "Katun/Akrilik"]), uv400=b(.7), colors=r.randint(1, 5), warranty_months=c([None, 6]), anti_crack=b(.5))
    if cat == "petfood":
        return dict(expiry_months=c([6, 12, 18]), weight_g=c([500, 1000, 1500, 10000]), flavors=c(["Ikan tuna, Salmon", "Ayam, Sapi", "Original"]), age_range=c(["Dewasa", "Anak (puppy/kitten)", "Semua usia"]))
    raise ValueError(cat)


def generate_products(seed=7):
    r = random.Random(seed)
    out, item, k = [], 1000001, 0
    for cat, (tag, (lo, hi), items) in CATS.items():
        for name, emoji in items:
            step = 1000 if hi >= 1000 else 5
            old = r.randrange(lo, hi + 1, step) * 1000 if hi >= 1000 else r.randrange(lo, hi + 1, 5) * 1000
            disc = r.choice([10, 16, 21, 28, 35, 49])
            attrs = {a: v for a, v in _attrs(cat, k, r).items() if v is not None}
            out.append(dict(item_id=item, name=name, category=cat, shop_id=500 + (item % 7), price=int(old * (100 - disc) / 100 // 100 * 100), old_price=old, disc=disc,
                            stock=r.choice([6, 9, 14, 18, 35, 60, 120, 300]), attrs=attrs, shop=dict(cod=r.random() < .9, voucher=r.random() < .85),
                            emoji=emoji, bg=PALETTE[(k * 7) % len(PALETTE)]))
            item += 1
            k += 1
    assert len(out) == 100 and len({p["emoji"] for p in out}) == 100 and len({p["name"] for p in out}) == 100, "products must be distinct"
    return out
