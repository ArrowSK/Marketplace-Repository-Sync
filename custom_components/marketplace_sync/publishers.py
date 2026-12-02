"""Bind automatic authorization to immutable public GitHub publisher identities."""
from urllib.parse import urlsplit
from .registration import Blocked

def valid_id(value):
    return type(value) is int and 0 < value < 10**24

async def publisher_pins(client, settings):
    pins = {}
    for source in settings.subscriptions:
        endpoint = "orgs" if source.kind == "org" else "users"
        data = await client.get(f"/{endpoint}/{source.owner}")
        expected_type = "Organization" if source.kind == "org" else "User"
        if (not isinstance(data, dict) or not valid_id(data.get("id"))
                or not isinstance(data.get("login"), str)
                or data["login"].casefold() != source.owner.casefold()
                or data.get("type") != expected_type):
            raise Blocked("publisher_identity_unverified")
        pins[f"{source.kind}:{source.owner.casefold()}"] = str(data["id"])
    for url in settings.catalogues:
        repository = "/".join(urlsplit(url).path.split("/")[1:3])
        data = await client.get("/repos/" + repository)
        if (not isinstance(data, dict) or not valid_id(data.get("id"))
                or not isinstance(data.get("full_name"), str)
                or data["full_name"].casefold() != repository.casefold()
                or data.get("private") is not False
                or data.get("visibility", "public") != "public"
                or not isinstance(data.get("owner"), dict)
                or not valid_id(data["owner"].get("id"))):
            raise Blocked("publisher_identity_unverified")
        pins["catalogue:" + url] = f'{data["owner"]["id"]}:{data["id"]}'
    return pins
