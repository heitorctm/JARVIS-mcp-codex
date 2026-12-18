"""Credencial do Context7 protegida pelo Windows para o usuário atual."""
import getpass
import json
import sys
from pathlib import Path

import win32crypt


ARQUIVO = Path(__file__).resolve().parents[1] / ".codex" / "context7.dpapi"


def main():
    if sys.argv[1:] == ["--configurar"]:
        if not sys.stdin.isatty():
            raise SystemExit("Use um terminal interativo.")
        chave = getpass.getpass("Chave Context7: ").strip()
        if not chave.startswith("ctx7sk-") or not chave.isprintable():
            raise SystemExit("Formato de chave inválido.")
        bloco = win32crypt.CryptProtectData(chave.encode(), "Context7", None, None, None, 1)
        temporario = ARQUIVO.with_suffix(".dpapi.tmp")
        temporario.write_bytes(bloco)
        temporario.replace(ARQUIVO)
        print("Chave protegida pelo Windows.")
    elif sys.argv[1:] == ["--headers"] and not sys.stdout.isatty():
        _, chave = win32crypt.CryptUnprotectData(ARQUIVO.read_bytes(), None, None, None, 1)
        print(json.dumps({"Authorization": "Bearer " + chave.decode()}))
    else:
        raise SystemExit("Para atualizar a chave, use --configurar.")


if __name__ == "__main__":
    main()
