"""Instala as DLLs de renderização do WeasyPrint na .venv local do Windows x64."""
import hashlib
import io
import sys
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import urlopen
from xml.sax.saxutils import escape


URL = "https://github.com/Kozea/WeasyPrint/releases/download/v70.0/weasyprint-windows-onedir.zip"
SHA256 = "ab1151f210b4e6bb7aa7a79e91a67e8ddb760094c107bfda55241b6aaefe7d53"
PASTA = Path(__file__).resolve().parents[1] / ".venv" / "pango"


def main():
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Este instalador local exige Windows de 64 bits.")
    with urlopen(URL, timeout=60) as resposta:
        pacote = resposta.read()
    if hashlib.sha256(pacote).hexdigest() != SHA256:
        raise SystemExit("O SHA-256 do arquivo do WeasyPrint diverge do esperado.")

    # Preserva a versão Python fixada em requirements.txt. Não instala o executável.
    PASTA.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(pacote)) as arquivo:
        for item in arquivo.namelist():
            caminho = PurePosixPath(item)
            if caminho.parent != PurePosixPath("onedir/weasyprint/_internal"):
                continue
            if caminho.match("lib*.dll") or caminho.name == "zlib1.dll":
                if not caminho.name.startswith(("libcrypto-", "libssl-")):
                    (PASTA / caminho.name).write_bytes(arquivo.read(item))

    cache = PASTA / "cache"
    cache.mkdir(exist_ok=True)
    (PASTA / "fonts.conf").write_text(
        "<fontconfig><dir>WINDOWSFONTDIR</dir><dir>WINDOWSUSERFONTDIR</dir>"
        f"<cachedir>{escape(cache.as_posix())}</cachedir></fontconfig>",
        encoding="utf-8",
    )
    print(f"Bibliotecas para PDF instaladas em {PASTA}")


if __name__ == "__main__":
    main()
