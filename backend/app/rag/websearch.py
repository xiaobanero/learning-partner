import os
from urllib.parse import urlsplit

import httpx


async def search(state, query):
    config = state.settings.active.tavily
    if not config.api_key:
        return []
    try:
        async with httpx.AsyncClient(timeout=15,transport=state.settings.transport,trust_env=False) as client:
            response = await client.post(os.getenv('TAVILY_BASE_URL','https://api.tavily.com').rstrip('/')+'/search',json={'api_key':config.api_key.get_secret_value(),'query':query,'max_results':config.max_results,'search_depth':config.search_depth})
            response.raise_for_status()
            results = response.json()['results']
        return [item for item in results if isinstance(item,dict) and urlsplit(item.get('url','')).scheme in ('http','https') and item.get('content') and type(item.get('score')) in (float,int) and item['score'] >= .3]
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        return []
