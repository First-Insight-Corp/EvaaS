from colorama import Fore, Style

def handle_exception(e):
    print(f"""
{Fore.RED}{Style.BRIGHT}
╔════════════════════════════════════════════╗
║         ⚠️  AN ERROR HAS OCCURRED! ⚠️     ║
╠════════════════════════════════════════════╣
║ {Fore.YELLOW}Exception Type: {Fore.CYAN}{type(e).__name__}{Fore.RED}                 
║ {Fore.YELLOW}Details:        {Fore.CYAN}{e}{Fore.RED}                         
╚════════════════════════════════════════════╝
{Style.RESET_ALL}""")
    
def show_highlighted(message):
    print(f"""
{Fore.RED}{Style.BRIGHT}
╔════════════════════════════════════════════╗
║         ⚠️ HERE IS OUR SESSION ID ⚠️      ║
╠════════════════════════════════════════════╣
║{Fore.YELLOW}{message}{Fore.RED}                          
╚════════════════════════════════════════════╝
{Style.RESET_ALL}""")



def show_custom_message(message):
    print(f"""
{Fore.GREEN}{Style.BRIGHT}
╔════════════════════════════════════════════╗
║             ✅ SUCCESS MESSAGE ✅         ║
╠════════════════════════════════════════════╣
║ {Fore.YELLOW}{message}{Fore.GREEN}                         
╚════════════════════════════════════════════╝
{Style.RESET_ALL}""")