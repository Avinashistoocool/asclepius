# Common

**Shared code.** Bus contract, bus helpers and the fleet-config loader used by every module and by both Sanjaya front ends.

| File | What |
|---|---|
| [`contract.py`](contract.py) / [`CONTRACT.md`](CONTRACT.md) | Endpoints, topics, message schemas, LOAD/START/ABORT/RECALL command API |
| [`bus.py`](bus.py) | msgpack PUB/SUB, XPUB/XSUB proxy, REQ/ROUTER, `Worker` base |
| [`config.py`](config.py) | Fleet YAML loader (pydantic) |

Design: [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
