"""Offline in-process dependency check, also runnable in a frozen sidecar."""
from io import BytesIO


def check_components():
    import ssl
    import truststore
    import opencc
    from PIL import Image
    import pypdfium2 as pdfium
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from . import __version__

    Image.init()  # Exercise dynamic plugin discovery after optional AVIF removal.
    image = Image.new("RGB", (8, 8), color=(17, 34, 51))
    formats = {}
    for kind in ("PNG", "JPEG"):
        data = BytesIO()
        image.save(data, format=kind)
        data.seek(0)
        with Image.open(data) as restored:
            restored.load()
            formats[kind] = restored.size == (8, 8) and restored.format == kind
    document = pdfium.PdfDocument.new()
    try:
        page = document.new_page(32, 32)
        bitmap = page.render(scale=1)
        rendered = bitmap.to_pil()
        sink = BytesIO()
        rendered.save(sink, format="PNG")
        raster_ok = rendered.size == (32, 32) and sink.getvalue().startswith(b'\x89PNG\r\n\x1a\n')
        rendered.close()
        bitmap.close()
        page.close()
    finally:
        document.close()
    key = Ed25519PrivateKey.generate()
    payload = b"OpenThesis local dependency verification"
    key.public_key().verify(key.sign(payload), payload)
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    checks = {"png": formats["PNG"], "jpeg": formats["JPEG"], "pdf_to_png": raster_ok,
        "simplified_to_traditional": opencc.OpenCC("s2t").convert("财务报告") == "財務報告",
        "traditional_to_simplified": opencc.OpenCC("t2s").convert("財務報告") == "财务报告",
        "system_certificate_verification": context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname,
        "ed25519_backend": True}
    return {"schema": "openthesis.runtime-components.v1", "version": __version__,
            "checks": checks, "passed": all(checks.values()), "network_calls": 0,
            "optional_formats": {"avif_registered": "AVIF" in Image.OPEN}}
