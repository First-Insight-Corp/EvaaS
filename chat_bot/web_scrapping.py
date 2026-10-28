
# import json
# import random
# import logging
# import requests
# from bs4 import BeautifulSoup
# from urllib.parse import urljoin, urlparse
# from django.http import JsonResponse
# from django.views.decorators.csrf import csrf_exempt
# from concurrent.futures import ThreadPoolExecutor, as_completed

# # Set up logging
# logging.basicConfig(level=logging.INFO)
# logger = logging.getLogger(__name__)

# # User-Agent rotation
# user_agents = [
#     'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3',
#     # Add more User-Agents here...
# ]

# def get_random_user_agent():
#     return random.choice(user_agents)

# def extract_text(url):
#     try:
#         session = requests.Session()
#         session.headers.update({
#             'User-Agent': get_random_user_agent(),
#             'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
#             'Accept-Language': 'en-US,en;q=0.5',
#             'Connection': 'keep-alive',
#         })
#         response = session.get(url, timeout=2)
#         response.raise_for_status()

#         soup = BeautifulSoup(response.text, 'lxml')
#         for script in soup(["script", "style"]):
#             script.decompose()

#         text = soup.get_text()
#         lines = (line.strip() for line in text.splitlines())
#         chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
#         text = '\n'.join(chunk for chunk in chunks if chunk)

#         return text
#     except requests.RequestException as e:
#         logger.error(f"Error extracting text from {url}: {e}")
#         return ""
#     except Exception as e:
#         logger.error(f"Unexpected error extracting text from {url}: {e}")
#         return ""

# def extract_links(url, soup):
#     links = set()
#     for link in soup.find_all('a', href=True):
#         link_url = urljoin(url, link['href'])
#         parsed_url = urlparse(link_url)
#         if parsed_url.netloc == urlparse(url).netloc:
#             links.add(link_url)
#     return links

# def crawl_url(url, max_depth, visited, depth=1):
#     try:
#         logger.info(f"Visiting: {url}")

#         # Skip unsupported file types
#         if url.lower().endswith(('.pdf', '.png', '.jpg', '.jpeg', '.gif')): 
#             logger.info(f"Skipping unsupported file type: {url}")
#             return []

#         # Skip if URL is already visited
#         if url in visited:
#             logger.info(f"Skipping already visited URL: {url}")
#             return []

#         # Mark URL as visited
#         visited.add(url)

#         # Extract text data from the URL
#         text_data = extract_text(url)

#         # Extract links from the URL
#         session = requests.Session()
#         session.headers.update({
#             'User-Agent': get_random_user_agent(),
#             'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
#             'Accept-Language': 'en-US,en;q=0.5',
#             'Connection': 'keep-alive',
#         })
#         response = session.get(url, timeout=5)
#         response.raise_for_status()
#         soup = BeautifulSoup(response.text, 'lxml')
#         links = extract_links(url, soup)

#         # Only return data if text is not empty
#         if text_data.strip():
#             data = {"url": url, "text": text_data}
#         else:
#             logger.info(f"Skipping URL with empty text: {url}")
#             data = {}

#         crawled_data = [data]

#         # Recursively crawl links if depth allows
#         if depth < max_depth:
#             with ThreadPoolExecutor(max_workers=10) as executor:
#                 futures = {executor.submit(crawl_url, link, max_depth, visited, depth + 1): link for link in links}
#                 for future in as_completed(futures):
#                     try:
#                         data = future.result()
#                         crawled_data.extend(data)
#                     except Exception as e:
#                         logger.error(f"Error crawling {url}: {e}")

#         return crawled_data
#     except Exception as e:
#         logger.error(f"Error crawling {url}: {e}")
#         return []


import json
import random
import logging
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from concurrent.futures import ThreadPoolExecutor, as_completed

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
logger = logging.getLogger(__name__)
logger.propagate = True

# User-Agent rotation
user_agents = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3',
    # Add more User-Agents here...
]

def get_random_user_agent():
    return random.choice(user_agents)

def extract_text(url):
    try:
        session = requests.Session()
        session.headers.update({
            'User-Agent': get_random_user_agent(),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Connection': 'keep-alive',
        })
        response = session.get(url, timeout=2)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'lxml')
        for script in soup(["script", "style"]):
            script.decompose()

        text = soup.get_text()
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = '\n'.join(chunk for chunk in chunks if chunk)

        return text
    except requests.RequestException as e:
        logger.error(f"Error extracting text from {url}: {e}")
        return ""
    except Exception as e:
        logger.error(f"Unexpected error extracting text from {url}: {e}")
        return ""

def extract_links(url, soup):
    links = set()
    for link in soup.find_all('a', href=True):
        link_url = urljoin(url, link['href'])
        parsed_url = urlparse(link_url)
        if parsed_url.netloc == urlparse(url).netloc:
            links.add(link_url)
    return links

def crawl_url(url, max_depth, visited, depth=1):
    try:
        logger.info(f"Scraping: {url}")

        # Skip unsupported file types
        if url.lower().endswith(('.pdf', '.png', '.jpg', '.jpeg', '.gif')): 
            logger.info(f"Skipping unsupported file type: {url}")
            return []

        # Skip if URL is already visited
        if url in visited:
            logger.info(f"Skipping already visited URL: {url}")
            return []

        # Mark URL as visited
        visited.add(url)

        # Extract text data from the URL
        text_data = extract_text(url)

        # Extract links from the URL
        session = requests.Session()
        session.headers.update({
            'User-Agent': get_random_user_agent(),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Connection': 'keep-alive',
        })
        response = session.get(url, timeout=5)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'lxml')
        links = extract_links(url, soup)

        # Only return data if text is not empty
        if text_data.strip():
            data = {"url": url, "text": text_data}
        else:
            logger.info(f"Skipping URL with empty text: {url}")
            data = {}

        crawled_data = [data]

        # Recursively crawl links if depth allows
        if depth < max_depth:
            with ThreadPoolExecutor(max_workers=10) as executor:
                futures = {executor.submit(crawl_url, link, max_depth, visited, depth + 1): link for link in links}
                for future in as_completed(futures):
                    link = futures[future]
                    try:
                        data = future.result()
                        crawled_data.extend(data)
                        logger.info(f"Scraped: {link}")
                    except Exception as e:
                        logger.error(f"Error crawling {link}: {e}")
                        logger.info(f"Skipped: {link}")

        return crawled_data
    except Exception as e:
        logger.error(f"Error crawling {url}: {e}")
        return []