from neo4j import GraphDatabase, TrustCustomCAs

try:
    import certifi
except ImportError:
    certifi = None


def create_neo4j_driver(uri: str, user: str, password: str, **kwargs):
    """
    Khởi tạo Neo4j Driver hỗ trợ kết nối Neo4j Aura (neo4j+s:// / bolt+s://) trên Windows.

    Trên Windows, Windows Certificate Store đôi khi thiếu root CA của Neo4j Aura (SSL.com),
    gây lỗi `SSLCertVerificationError: self-signed certificate in certificate chain` khi dùng
    `neo4j+s://`. Hàm này chuyển sang scheme gốc kèm `encrypted=True` và `TrustCustomCAs(certifi.where())`
    để vẫn xác thực chứng chỉ TLS và hostname đầy đủ.
    """
    scheme, sep, rest = uri.partition("://")
    lower_scheme = scheme.lower()

    if sep and lower_scheme in {"neo4j+s", "bolt+s"} and certifi is not None:
        base_scheme = lower_scheme.removesuffix("+s")
        uri = f"{base_scheme}://{rest}"
        kwargs.setdefault("encrypted", True)
        kwargs.setdefault("trusted_certificates", TrustCustomCAs(certifi.where()))

    return GraphDatabase.driver(uri, auth=(user, password), **kwargs)

