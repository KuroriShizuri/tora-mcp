# TORA MCP — configs for Bash-based agent CLIs (NOT Cursor)
#
# Replace C:\path\to\bridge with the real Windows folder where you
# copied bridge/. The server runs from Bash via stdio:
#   python C:\path\to\bridge\tora_mcp_server.py
# Python 3.10+ on the Windows machine needs: pip install mcp pywinauto
# and TORA installed (C:\Program Files\vbTora98\tora.exe).

# --- Claude Code CLI (~/.claude.json) ---
# {
#   "mcpServers": {
#     "tora": {
#       "command": "python",
#       "args": ["C:\\path\\to\\bridge\\tora_mcp_server.py"],
#       "env": { "TORA_EXE": "C:\\Program Files\\vbTora98\\tora.exe" }
#     }
#   }
# }
# Or from the CLI: claude mcp add tora -- python C:\path\to\bridge\tora_mcp_server.py

# --- Codex CLI (~/.codex/config.toml) ---
# [mcp_servers.tora]
# command = "python"
# args = ["C:\\path\\to\\bridge\\tora_mcp_server.py"]
# [mcp_servers.tora.env]
# TORA_EXE = "C:\\Program Files\\vbTora98\\tora.exe"

# --- Pi (~/.pi/agent/mcp.json) ---
# {
#   "mcpServers": {
#     "tora": {
#       "command": "python",
#       "args": ["C:\\path\\to\\bridge\\tora_mcp_server.py"],
#       "env": { "TORA_EXE": "C:\\Program Files\\vbTora98\\tora.exe" }
#     }
#   }
# }

# --- OpenCode (opencode.jsonc) ---
# {
#   "$schema": "https://opencode.ai/config.json",
#   "mcp": {
#     "tora": {
#       "type": "local",
#       "command": ["python", "C:\\path\\to\\bridge\\tora_mcp_server.py"],
#       "environment": { "TORA_EXE": "C:\\Program Files\\vbTora98\\tora.exe" }
#     }
#   }
# }

# --- No MCP client? Use the CLI wrapper directly from Bash ---
#   python C:\path\to\bridge\tora_cli.py status
#   python C:\path\to\bridge\tora_cli.py write-lp --title "Reddy Mikks" \
#       --sense Maximize --vars Exterior,Interior --objective 5,4 \
#       --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" --out problem.txt
#   python C:\path\to\bridge\tora_cli.py solve-lp --file problem.txt --json
