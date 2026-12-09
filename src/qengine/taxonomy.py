"""Canonical question intents (the nodes of the question graph).

Each intent is tied to a product attribute (`ok`): a chip may only be recommended for a product
that actually has that attribute, so a lunch bag never gets "bisa air panas?".
`ans` builds the suggested answer shown to the host from the same attribute.
"""
import re

TRANSACTIONAL = {"cod", "ongkir", "voucher", "garansi", "stok", "original", "retur"}

# groups of related intents: used by the simulator to make follow-up questions correlated
RELATED = [
    {"panas", "dingin", "bocor", "kapasitas_ml", "cup_holder"},
    {"bahan", "cuci", "tahan_air", "kantong", "muat_bekal"},
    {"oven", "microwave", "bayi", "isi_set", "dishwasher"},
    {"ukuran", "fit", "stretch", "warna"},
    {"cod", "ongkir", "retur", "voucher", "garansi"},
    {"baterai", "anc", "ios", "tahan_air"},
    {"bpom", "halal", "jenis_kulit", "expired"},
    {"kompatibel", "anti_pecah", "warna"},
    {"watt", "kapasitas_l", "dishwasher", "garansi"},
    {"hypo", "usia", "isi_set", "ukuran"},
    {"storage", "baterai", "garansi", "tahan_air"},
    {"dimensi", "berat", "bahan", "warna"},
    {"rasa", "halal", "expired", "isi_set"},
    {"tahan_lama", "jenis_kulit", "bpom", "warna"},
    {"muat_laptop", "kapasitas_l", "kantong", "tahan_air"},
    {"uv", "anti_pecah", "warna", "bahan"},
]


def _a(p):
    return p["attrs"]


def has(p, *keys):
    return any(_a(p).get(k) is not None for k in keys)


def yn(v, y, n):
    return y if v else n


def _intent(id, label, q, ok, ans, kw, para, base=1.0):
    return dict(id=id, label=label, q=q, ok=ok, ans=ans, kw=[re.compile(k, re.I) for k in kw], para=para, base=base)


INTENT_LIST = [
    # ---- transactional / shop level ----
    _intent("cod", "Bisa COD", "Bisa COD?", lambda p: p["shop"]["cod"], lambda p: "Ya, COD tersedia",
            [r"\bcod\b", r"bayar (di )?(tempat|rumah)", r"cash on delivery"],
            ["bisa cod ga kak", "cod bisa?", "bisa bayar di tempat ga", "min bisa cod ke daerah saya?"], 3.0),
    _intent("ongkir", "Ongkir", "Ongkirnya ke daerahku berapa?", lambda p: True, lambda p: "Cek ongkir di halaman checkout",
            [r"ongkir", r"ongkos kirim", r"biaya kirim", r"pengiriman ke"],
            ["ongkir ke medan berapa kak", "ongkirnya berapa ya", "kirim ke luar jawa berapa ongkirnya", "gratis ongkir ga?"], 2.2),
    _intent("voucher", "Voucher", "Ada voucher tambahan?", lambda p: p["shop"]["voucher"], lambda p: "Ya, cek voucher di keranjang",
            [r"voucher", r"diskon", r"potongan", r"promo", r"kode"],
            ["ada voucher lagi ga kak", "diskonnya sampai kapan", "ada promo tambahan?", "kode voucher nya apa"], 1.6),
    _intent("garansi", "Garansi", "Ada garansi resmi?", lambda p: has(p, "warranty_months"),
            lambda p: f"Garansi {_a(p)['warranty_months']} bulan",
            [r"garansi", r"warranty", r"servis resmi", r"klaim"],
            ["ada garansi ga kak", "garansinya berapa lama", "garansi resmi ya?", "kalo rusak bisa klaim garansi?"], 1.3),
    _intent("stok", "Stok", "Stoknya masih ada?", lambda p: p["stock"] <= 20, lambda p: f"Sisa {p['stock']} pcs",
            [r"stok", r"stock", r"\bready\b", r"masih ada", r"sisa"],
            ["ready kak?", "stok masih ada ga", "masih ada stoknya?", "sisa berapa pcs kak"], 1.4),
    _intent("original", "Original", "Barangnya original?", lambda p: True, lambda p: "Ya, produk original",
            [r"\bori\b", r"original", r"asli", r"\bkw\b", r"palsu"],
            ["ini ori kan kak", "original ga nih", "bukan kw kan?", "barangnya asli?"], 1.2),
    _intent("retur", "Bisa retur", "Bisa retur kalau tidak cocok?", lambda p: True, lambda p: "Ya, bisa retur sesuai ketentuan toko",
            [r"retur", r"\breturn\b", r"tukar", r"refund", r"kembalikan"],
            ["bisa retur ga kalo ga cocok", "kalo salah bisa tukar?", "bisa refund ga kak", "retur gampang ga"], 1.2),
    # ---- attribute intents ----
    _intent("kapasitas_ml", "Kapasitas", "Muat berapa ml?", lambda p: has(p, "capacity_ml"), lambda p: f"{_a(p)['capacity_ml']} ml",
            [r"\bml\b", r"mililiter"],
            ["muat berapa ml kak", "kapasitasnya berapa ml", "isinya berapa ml ya", "berapa ml sih ini"], 2.0),
    _intent("kapasitas_l", "Kapasitas liter", "Kapasitasnya berapa liter?", lambda p: has(p, "capacity_l"), lambda p: f"{_a(p)['capacity_l']} liter",
            [r"liter", r"\bl\b"],
            ["kapasitasnya berapa liter", "muat berapa liter kak", "literan berapa ini", "isi berapa liter ya"], 2.0),
    _intent("bahan", "Bahan", "Bahannya apa?", lambda p: has(p, "material"), lambda p: str(_a(p)["material"]),
            [r"bahan", r"material", r"terbuat dari", r"stainless", r"katun", r"tritan"],
            ["bahannya apa kak", "terbuat dari apa ya", "materialnya apa nih", "bahannya aman ga?"], 2.0),
    _intent("warna", "Pilihan warna", "Ada warna lain?", lambda p: (_a(p).get("colors") or 0) > 1, lambda p: f"{_a(p)['colors']} pilihan warna",
            [r"warna", r"colou?r", r"varian"],
            ["ada warna lain ga", "warna apa aja kak", "yang warna hitam ada?", "varian warnanya apa saja"], 1.8),
    _intent("panas", "Tahan panas", "Bisa untuk air panas?", lambda p: has(p, "hot_safe"),
            lambda p: yn(_a(p)["hot_safe"], "Ya, aman air panas", "Tidak untuk air panas"),
            [r"air panas", r"\bpanas\b", r"\bhot\b", r"mendidih", r"seduh"],
            ["bisa buat air panas ga kak", "tahan panas ga ya", "aman buat seduh kopi panas?", "bisa isi air mendidih?"], 2.4),
    _intent("dingin", "Tahan dingin", "Dingin tahan berapa jam?", lambda p: (_a(p).get("insulated_hours") or 0) > 0,
            lambda p: f"Suhu bertahan ±{_a(p)['insulated_hours']} jam",
            [r"dingin", r"\bes\b", r"cold", r"tahan.*jam", r"awet.*(dingin|panas)"],
            ["dinginnya tahan berapa jam", "es nya awet berapa lama", "bisa nahan dingin seharian?", "tahan dingin berapa jam kak"], 1.8),
    _intent("bocor", "Anti bocor", "Anti bocor nggak?", lambda p: has(p, "leakproof"), lambda p: yn(_a(p)["leakproof"], "Ya, anti bocor", "Tidak 100% anti bocor"),
            [r"bocor", r"rembes", r"tumpah", r"leak"],
            ["anti bocor ga kak", "kalo dimasukin tas bocor ga", "tutupnya rapat ga? takut tumpah", "bocor ga ya"], 2.0),
    _intent("cup_holder", "Muat cup holder", "Muat di cup holder mobil?", lambda p: has(p, "cup_holder"),
            lambda p: yn(_a(p)["cup_holder"], "Ya, muat", "Tidak muat cup holder standar"),
            [r"cup ?holder", r"tempat gelas", r"muat.*mobil"],
            ["muat di cup holder mobil ga", "bisa masuk tempat gelas mobil?", "cupholder avanza muat kak?", "diameter bawahnya muat cup holder?"], 1.2),
    _intent("muat_bekal", "Muat bekal", "Muat berapa kotak bekal?", lambda p: has(p, "boxes"), lambda p: f"Muat {_a(p)['boxes']} kotak bekal",
            [r"kotak bekal", r"muat.*(kotak|tupperware|lunch ?box)", r"bisa.*isi.*kotak"],
            ["muat berapa kotak bekal kak", "bisa isi 2 lunch box ga", "muat tupperware ukuran sedang?", "kotak bekal saya muat ga"], 2.2),
    _intent("cuci", "Bisa dicuci", "Bisa dicuci mesin?", lambda p: has(p, "washable"), lambda p: yn(_a(p)["washable"], "Ya, bisa dicuci", "Cuci manual"),
            [r"cuci", r"laundry", r"washable", r"mesin cuci"],
            ["bisa dicuci mesin ga", "cara cucinya gimana kak", "boleh masuk mesin cuci?", "gampang dicuci ga"], 1.8),
    _intent("kantong", "Kantong samping", "Ada kantong samping?", lambda p: has(p, "pockets"), lambda p: yn(_a(p)["pockets"], "Ya, ada kantong samping", "Tidak ada"),
            [r"kantong", r"saku", r"pocket", r"kompartemen"],
            ["ada kantong sampingnya ga", "ada saku buat botol minum?", "kompartemennya berapa", "ada pocket depan?"], 1.4),
    _intent("tahan_air", "Tahan air", "Tahan air / keringat?", lambda p: has(p, "waterproof", "water_resistant"),
            lambda p: yn(_a(p).get("waterproof") or _a(p).get("water_resistant"), "Ya, tahan air", "Tidak tahan air"),
            [r"tahan air", r"waterproof", r"anti air", r"keringat", r"hujan", r"ipx", r"water ?resistant"],
            ["tahan air ga kak", "kalo kehujanan aman?", "waterproof ya?", "tahan keringat buat olahraga?"], 1.9),
    _intent("oven", "Aman oven", "Aman untuk oven?", lambda p: has(p, "oven_safe"), lambda p: yn(_a(p)["oven_safe"], "Ya, aman oven", "Tidak aman oven"),
            [r"\boven\b"],
            ["aman buat oven ga", "bisa masuk oven?", "tahan suhu oven berapa derajat", "boleh dipanggang di oven?"], 2.0),
    _intent("microwave", "Aman microwave", "Aman untuk microwave?", lambda p: has(p, "microwave_safe"),
            lambda p: yn(_a(p)["microwave_safe"], "Ya, aman microwave", "Tidak untuk microwave"),
            [r"microwave", r"mikrowave"],
            ["bisa dipanasin di microwave?", "aman microwave kak", "tutupnya ikut microwave ga", "boleh masuk microwave"], 2.0),
    _intent("bayi", "Aman bayi", "Aman untuk bayi?", lambda p: has(p, "baby_safe"), lambda p: yn(_a(p)["baby_safe"], "Ya, aman untuk bayi", "Tidak untuk bayi"),
            [r"bayi", r"mpasi", r"\bbaby\b", r"anak"],
            ["aman buat bayi ga kak", "bisa buat newborn?", "bpa free ga buat bayi", "aman dipakai baby kak"], 1.6),
    _intent("isi_set", "Isi set", "Satu set isi berapa?", lambda p: has(p, "set_pcs", "pcs"), lambda p: f"{_a(p).get('set_pcs') or _a(p).get('pcs')} pcs per set",
            [r"isi (set|berapa)", r"satu set", r"per set", r"berapa pcs", r"jumlah"],
            ["satu set isi berapa kak", "isinya berapa pcs", "ini dapet berapa biji", "jumlah per paket berapa"], 1.6),
    _intent("dishwasher", "Aman dishwasher", "Aman dishwasher?", lambda p: has(p, "dishwasher_safe"),
            lambda p: yn(_a(p)["dishwasher_safe"], "Ya, aman dishwasher", "Cuci manual"),
            [r"dishwasher", r"mesin cuci piring"],
            ["aman masuk dishwasher ga", "bisa dicuci pake dishwasher?", "cuci piring mesin boleh?", "dishwasher safe ga kak"], 1.3),
    _intent("ukuran", "Size chart", "Ukurannya ada apa saja?", lambda p: has(p, "size_range"), lambda p: f"Ukuran {_a(p)['size_range']}",
            [r"ukuran", r"\bsize\b", r"\bsz\b", r"all size", r"nomor"],
            ["ukurannya ada apa aja kak", "size apa aja yang ready", "ada all size ga", "ukuran 40 ada?"], 2.6),
    _intent("fit", "Muat berapa kg", "Muat untuk berat badan berapa?", lambda p: has(p, "fit"), lambda p: f"Fit: {_a(p)['fit']}",
            [r"muat (untuk )?\d+ ?kg", r"berat badan", r"\bbb\b", r"kekecilan", r"kebesaran", r"\bfit\b", r"longgar", r"ngepas"],
            ["bb 60 kg muat size apa kak", "kalo bb 70 kebesaran ga", "ini ngepas apa longgar", "bb 55 pake m muat?"], 2.4),
    _intent("stretch", "Bahan stretch", "Bahannya melar / stretch?", lambda p: has(p, "stretch"), lambda p: yn(_a(p)["stretch"], "Ya, ada stretch", "Tidak stretch"),
            [r"stretch", r"melar", r"elastis", r"lentur"],
            ["bahannya melar ga kak", "ada stretch nya ga", "elastis ga bahannya", "lentur ga bahannya?"], 1.3),
    _intent("ios", "Support iPhone", "Bisa dipakai di iPhone?", lambda p: has(p, "ios_support"), lambda p: yn(_a(p)["ios_support"], "Ya, support iPhone", "Tidak support iPhone"),
            [r"iphone", r"\bios\b", r"apple"],
            ["bisa dipake di iphone ga", "support ios ga kak", "iphone 13 bisa konek?", "cocok buat apple?"], 1.8),
    _intent("baterai", "Baterai", "Baterai tahan berapa jam?", lambda p: has(p, "battery_hours"), lambda p: f"Baterai ±{_a(p)['battery_hours']} jam",
            [r"baterai", r"battery", r"tahan berapa jam", r"daya tahan"],
            ["baterainya tahan berapa jam", "awet ga baterainya", "sekali charge berapa jam kak", "daya tahan baterai berapa lama"], 2.4),
    _intent("anc", "Noise cancelling", "Ada noise cancelling?", lambda p: has(p, "anc"), lambda p: yn(_a(p)["anc"], "Ya, ada ANC", "Tidak ada ANC"),
            [r"\banc\b", r"noise cancel", r"peredam"],
            ["ada anc nya ga kak", "noise cancelling ya?", "bisa redam suara bising?", "anc nya bagus ga"], 1.6),
    _intent("bpom", "BPOM", "Sudah BPOM?", lambda p: has(p, "bpom"), lambda p: yn(_a(p)["bpom"], "Ya, terdaftar BPOM", "Belum BPOM"),
            [r"bpom", r"terdaftar", r"izin edar"],
            ["udah bpom belum kak", "terdaftar bpom ga", "ada izin edarnya?", "bpom ya produknya"], 2.4),
    _intent("halal", "Halal", "Sudah halal?", lambda p: has(p, "halal"), lambda p: yn(_a(p)["halal"], "Ya, bersertifikat halal", "Belum bersertifikat halal"),
            [r"halal"],
            ["halal ga kak", "ada sertifikat halal?", "udah halal belum", "produk halal ya?"], 1.8),
    _intent("jenis_kulit", "Jenis kulit", "Cocok untuk jenis kulit apa?", lambda p: has(p, "skin_type"), lambda p: f"Cocok untuk kulit {_a(p)['skin_type']}",
            [r"jenis kulit", r"kulit (sensitif|berminyak|kering)", r"berjerawat", r"cocok untuk kulit"],
            ["cocok buat kulit berminyak ga", "kulit sensitif aman?", "buat kulit berjerawat bisa?", "cocok untuk jenis kulit apa"], 2.6),
    _intent("expired", "Expired", "Expired kapan?", lambda p: has(p, "expiry_months"), lambda p: f"Masa simpan {_a(p)['expiry_months']} bulan",
            [r"expired", r"kadaluarsa", r"\bexp\b", r"masa simpan"],
            ["expired kapan kak", "exp nya sampai kapan", "kadaluarsa berapa bulan", "masa simpannya berapa lama"], 1.7),
    _intent("kompatibel", "Kompatibilitas", "Kompatibel dengan perangkat apa?", lambda p: has(p, "compat_models"), lambda p: f"Cocok untuk {_a(p)['compat_models']}",
            [r"cocok (untuk|buat) (hp|iphone|samsung|oppo)", r"compatible", r"kompatibel", r"tipe hp", r"buat (hp|iphone)", r"windows", r"\bmac(os|book)?\b", r"linux"],
            ["cocok buat hp samsung a54?", "tipe hp apa aja yang bisa", "kompatibel sama windows dan mac?", "bisa dipakai di perangkat apa aja"], 2.8),
    _intent("anti_pecah", "Anti pecah", "Anti pecah / anti crack?", lambda p: has(p, "anti_crack"), lambda p: yn(_a(p)["anti_crack"], "Ya, anti pecah", "Tidak anti pecah"),
            [r"anti pecah", r"anti crack", r"tahan banting", r"\bpecah\b"],
            ["anti pecah ga kak", "kalo jatuh aman ga", "tahan banting ya?", "anti crack beneran?"], 2.0),
    _intent("watt", "Daya listrik", "Berapa watt?", lambda p: has(p, "watt"), lambda p: f"{_a(p)['watt']} watt",
            [r"watt", r"\bw\b", r"daya listrik", r"listrik"],
            ["berapa watt kak", "boros listrik ga", "dayanya berapa watt ya", "listrik 450w kuat?"], 2.2),
    _intent("anti_licin", "Anti licin", "Sol anti licin?", lambda p: has(p, "anti_slip"), lambda p: yn(_a(p)["anti_slip"], "Ya, sol anti licin", "Tidak anti licin"),
            [r"licin", r"anti slip", r"anti selip", r"\bgrip\b"],
            ["solnya anti licin ga", "licin ga kalo basah", "ada grip nya?", "anti selip ya kak"], 1.8),
    _intent("hypo", "Hypoallergenic", "Aman untuk kulit bayi / hypoallergenic?", lambda p: has(p, "hypoallergenic"),
            lambda p: yn(_a(p)["hypoallergenic"], "Ya, hypoallergenic", "Belum teruji hypoallergenic"),
            [r"hypo", r"alergi", r"iritasi", r"ruam", r"lembut"],
            ["aman ga bikin ruam", "hypoallergenic ga kak", "bayi saya alergi aman ga?", "lembut ga bahannya"], 2.2),
    _intent("usia", "Cocok usia", "Cocok untuk usia berapa?", lambda p: has(p, "age_range"), lambda p: f"Usia {_a(p)['age_range']}",
            [r"usia", r"umur", r"\bbulan\b", r"\btahun\b", r"newborn", r"\bnb\b", r"dewasa", r"puppy"],
            ["cocok buat umur berapa kak", "untuk usia berapa ya", "ada batas usia pemakaian?", "anak umur 3 tahun bisa?"], 2.2),
    # ---- added for the diversified catalog ----
    _intent("dimensi", "Dimensi", "Ukuran / dimensinya berapa cm?", lambda p: has(p, "dimension_cm"), lambda p: f"{_a(p)['dimension_cm']}",
            [r"dimensi", r"panjang", r"lebar", r"\bcm\b", r"berapa cm", r"ukuran produk"],
            ["dimensinya berapa cm kak", "panjang lebarnya berapa", "ukuran produknya berapa cm", "gedenya seberapa kak"], 1.8),
    _intent("berat", "Berat", "Beratnya berapa gram?", lambda p: has(p, "weight_g"), lambda p: f"{_a(p)['weight_g']} gram",
            [r"berat(nya)?\b", r"\bgram\b", r"\bgr\b", r"\bkg\b"],
            ["beratnya berapa gram kak", "berat bersihnya berapa", "berapa gram isinya", "berat total berapa ya"], 1.6),
    _intent("rasa", "Pilihan rasa", "Ada rasa apa saja?", lambda p: has(p, "flavors"), lambda p: f"Rasa: {_a(p)['flavors']}",
            [r"\brasa\b", r"varian rasa", r"flavou?r", r"pedas", r"manis"],
            ["ada rasa apa aja kak", "varian rasanya apa saja", "yang rasa pedas ada?", "rasa original ada ga"], 2.4),
    _intent("storage", "Memori", "Memorinya berapa GB?", lambda p: has(p, "storage_gb"), lambda p: f"{_a(p)['storage_gb']} GB",
            [r"\bgb\b", r"memori", r"memory", r"\bram\b", r"storage", r"penyimpanan"],
            ["memorinya berapa gb kak", "ram sama storage berapa", "penyimpanannya berapa", "ada yang 256gb ga"], 2.6),
    _intent("tahan_lama", "Tahan lama", "Tahan berapa jam di wajah?", lambda p: has(p, "longwear_hours"), lambda p: f"Tahan ±{_a(p)['longwear_hours']} jam",
            [r"tahan lama", r"luntur", r"smudge", r"transfer", r"jam di wajah", r"longlasting"],
            ["tahan lama ga kak", "luntur ga kalo kena minyak", "tahan berapa jam di wajah", "bisa seharian ga lunturnya"], 2.2),
    _intent("muat_laptop", "Muat laptop", "Muat laptop berapa inci?", lambda p: has(p, "laptop_inch"), lambda p: f"Muat laptop hingga {_a(p)['laptop_inch']} inci",
            [r"laptop", r"\binci\b", r"\binch\b"],
            ["muat laptop 14 inci ga kak", "bisa masuk laptop berapa inci", "laptop 15.6 muat?", "ada sekat laptopnya?"], 2.4),
    _intent("uv", "Proteksi UV", "Ada proteksi UV?", lambda p: has(p, "uv400"), lambda p: yn(_a(p)["uv400"], "Ya, proteksi UV400", "Tidak ada proteksi UV"),
            [r"\buv\b", r"silau", r"anti radiasi", r"polarized", r"blue ?light"],
            ["ada proteksi uv ga kak", "anti silau ga", "uv400 beneran?", "bisa nahan sinar biru layar?"], 1.6),
]

INTENTS = {i["id"]: i for i in INTENT_LIST}


def eligible_intents(product):
    return [i["id"] for i in INTENT_LIST if i["ok"](product)]


def hidden_intents(product, limit=8):
    return [{"id": i["id"], "q": i["q"]} for i in INTENT_LIST if not i["ok"](product)][:limit]
