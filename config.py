# checko-pipeline settings
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
DB_PATH = os.path.join(DATA_DIR, 'companies.db')
LOG_DIR = os.path.join(BASE_DIR, 'logs')

# Checko: прямой доступ (без прокси)
USE_PROXY_FOR_CHECKO = False
CHECKO_BASE_URL = 'https://checko.ru'
CHECKO_PROXIES = []

# РКН: прямой доступ, прокси не нужен
RKN_BASE_URL = 'https://pd.rkn.gov.ru'
RKN_SEARCH_URL = 'https://pd.rkn.gov.ru/operators-registry/operators-list/?act=search&name_full=&inn={inn}&regn='
RKN_OPERATOR_URL = 'https://pd.rkn.gov.ru/operators-registry/operators-list/?act=search&regn={regn}'

# Задержки между запросами (сек)
CHECKO_DELAY_MIN = 1.0
CHECKO_DELAY_MAX = 2.0
RKN_DELAY_MIN = 0.1
RKN_DELAY_MAX = 0.6

# HTTP
REQUEST_TIMEOUT = 15
MAX_RETRIES = 3

# Воркеры обогащения
CHECKO_WORKERS = 1
RKN_WORKERS = 3