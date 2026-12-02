"""Integration constants."""
DOMAIN = "marketplace_sync"
NAME = "Marketplace Repository Sync"
PLATFORMS = ["sensor", "button"]
DEFAULTS = {"sources": "", "catalogues": "", "topic": "", "exclude": "", "include_forks": True,
            "interval_hours": 6, "github_token": ""}
