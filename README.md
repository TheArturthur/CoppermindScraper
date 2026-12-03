# CoppermindScraper

A visualisation of the copperminde wiki

https://malthemester.github.io/CoppermindScraper/

## Running it

Coppermind sits behind a Cloudflare challenge, so plain HTTP requests get a 403.
`CosmereWiki.py` fetches pages through [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr)
(`http://localhost:8191/v1` by default, override with `FLARESOLVERR_URL`).

```bash
pip install -r requirements.txt
python CosmereWiki.py --lang es --workers 3   # crawl from "Cosmere", write Cosmere/*.md (Obsidian)
python CosmereWiki.py --resume                # continue an interrupted crawl
python WikiToNodes.py                         # Cosmere/*.md -> NodeGraphCoppermind/src/*.json
```

`WikiToNodes.py` works offline from the markdown pages. Redirects are stored as
Obsidian `aliases`, so `[[Redirect]]` links resolve both in Obsidian and in the graph.
