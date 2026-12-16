@echo off
cd /d "C:\inetpub\wwwroot\Patient_facing_chatbot\Development_Code_Tools_agents_EVAAS"
call evaas_env\Scripts\activate.bat
REM MCP_AUTH_TOKEN is required (environment or .env). mcp_server.py exits if it is missing
REM so this launcher never leaves an open gpt-4o/Pinecone listener on the network.
python mcp_server.py
if errorlevel 1 (
  echo ERROR: mcp_server.py failed — ensure MCP_AUTH_TOKEN is set to a strong secret.
  exit /b 1
)
