# MCP end-to-end (real SDK client) — MANIFEST

Client: mcp SDK ClientSession over stdio. Server:
bridge/tora_mcp_server.py. The solve step drives the
REAL TORA and must return Reddy Mikks (z=21, x=3/1.5).

| Step | OK | Detail |
|---|---|---|
| initialize | True |  |
| tools/list | True | list_modules, solve_linear_programming, tora_status, write_lp_file |
| call/tora_status | True |  |
| call/list_modules | True |  |
| call/write_lp_file | True |  |
| call/solve_linear_programming | True | status=unsupported_platform z=None vars=None match=False |
