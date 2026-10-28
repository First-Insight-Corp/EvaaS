@echo off
cd /d "C:\inetpub\wwwroot\Patient_facing_chatbot\Development_Code_Tools_agents_EVAAS"
call evaas_env\Scripts\activate.bat
python mcp_server.py