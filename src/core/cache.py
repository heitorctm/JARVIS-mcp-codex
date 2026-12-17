#!/usr/bin/env python3
"""Cache em memória com TTL — thread-safe, para lookups baratos e estáveis.

Uso: `cache = CacheTTL(ttl_segundos)`; `cache.get(chave)` devolve o valor ou
None se ausente/expirado; `cache.set(chave, valor)` grava com o relógio atual.

NUNCA cacheie erro: quem chama só faz `set()` em SUCESSO — assim uma falha
transitória (banco fora, timeout) não fica "presa" no cache até o TTL vencer.
"""
import threading
import time
from typing import Any, Dict, Optional, Tuple


class CacheTTL:
    """Cache chave→valor com expiração por TTL (segundos), protegido por Lock.

    Baseado em time.monotonic() (imune a ajuste de relógio do sistema).
    """

    def __init__(self, ttl_segundos: float):
        self._ttl = ttl_segundos
        self._lock = threading.Lock()
        self._dados: Dict[Any, Tuple[float, Any]] = {}

    def get(self, chave: Any) -> Optional[Any]:
        """Devolve o valor da chave, ou None se não existe ou já expirou."""
        with self._lock:
            entrada = self._dados.get(chave)
            if entrada is None:
                return None
            gravado_em, valor = entrada
            if time.monotonic() - gravado_em > self._ttl:
                # expirado: remove e trata como ausente
                del self._dados[chave]
                return None
            return valor

    def set(self, chave: Any, valor: Any) -> None:
        """Grava o valor com o timestamp atual (chame SÓ em sucesso — nunca cacheie erro)."""
        with self._lock:
            self._dados[chave] = (time.monotonic(), valor)
