"""Demo product catalog and order lookup for the TokoPintar Voice hotline.

This is demo data for the hackathon submission: a fictional small shop so
judges can try asking about products, placing an order, and checking an
order status on a live call. No real money moves here.
"""

PRODUCTS = [
    {
        "name": "Keripik Singkong Balado",
        "size": "250 gram",
        "price_idr": 15000,
        "price_words": "lima belas ribu rupiah",
        "stock": "tersedia",
    },
    {
        "name": "Kopi Robusta Boyolali",
        "size": "200 gram",
        "price_idr": 28000,
        "price_words": "dua puluh delapan ribu rupiah",
        "stock": "tersedia",
    },
    {
        "name": "Batik Tulis Mega Mendung",
        "size": "satu potong kain",
        "price_idr": 185000,
        "price_words": "seratus delapan puluh lima ribu rupiah",
        "stock": "tersedia, tinggal tiga potong",
    },
    {
        "name": "Madu Hutan Sumbawa",
        "size": "500 mililiter",
        "price_idr": 120000,
        "price_words": "seratus dua puluh ribu rupiah",
        "stock": "tersedia",
    },
    {
        "name": "Gula Aren Asli",
        "size": "500 gram",
        "price_idr": 25000,
        "price_words": "dua puluh lima ribu rupiah",
        "stock": "tersedia",
    },
    {
        "name": "Teh Melati",
        "size": "100 gram",
        "price_idr": 18000,
        "price_words": "delapan belas ribu rupiah",
        "stock": "habis, restok minggu depan",
    },
]

# Demo orders judges can ask about: "cek pesanan TP-1001".
ORDERS = {
    "TP-1001": ("dua bungkus Keripik Singkong Balado", "sudah dikirim, sampai besok"),
    "TP-1002": ("satu botol Madu Hutan Sumbawa", "sedang dikemas, dikirim hari ini"),
    "TP-1003": (
        "satu potong Batik Tulis Mega Mendung",
        "sudah sampai dan diterima pembeli",
    ),
}


def build_catalog_text() -> str:
    """Catalog as plain text injected into the LLM system prompt."""
    lines = []
    for product in PRODUCTS:
        lines.append(
            f"- {product['name']} ({product['size']}): "
            f"{product['price_words']}, {product['stock']}."
        )
    return "\n".join(lines)


def lookup_order(order_id: str) -> str:
    """Spoken answer for an order-status question."""
    order_id = order_id.upper()
    if order_id in ORDERS:
        items, status = ORDERS[order_id]
        return (
            f"Pesanan {order_id} berisi {items}, statusnya {status}. "
            "Ada lagi yang bisa saya bantu?"
        )
    return (
        f"Maaf, saya tidak menemukan pesanan {order_id}. "
        "Nomor pesanan demo yang tersedia adalah TP-1001, TP-1002, dan TP-1003. "
        "Boleh sebutkan lagi nomor pesanannya?"
    )
