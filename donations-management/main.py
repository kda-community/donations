import asyncio
import os
from decimal import Decimal
from aiohttp import ClientSession
from datetime import datetime, timezone
from cache import AsyncLRU
import json
import yaml

import os

CG_APIKEY = os.environ["CG_APIKEY"]
APIKEY = os.environ["ETHERSCAN_APIKEY"]


ETHERSCAN="https://api.etherscan.io/v2/api"

COINGECKO = "https://api.coingecko.com/api/v3"
ESTATS = "https://estats.chainweb-community.org/txs/account/"
PAGE_SIZE = 100
SUPPORTED_TOKENS= ["USDC", "USDT", "ETH"]

DONATORS_FILE="../donators.yaml"
RESULTS_FILE="../output/donations.json"

DONATORS = {}

ETHEREUM_ACCOUNTS = [
    "0x8A1332EeF84f6528A3C33710174eca7E65a5aF21"

]

KADENA_ACCOUNTS = [
    "k:01b69700f91e697b4df407796e8a87ecb743e634eb9bca5a93fa24e93e8b9725"
]

KADENA_TOKENS = [
    "coin",
    "n_e595727b657fbbb3b8e362a05a7bb8d12865c1ff.kb-USDC"
]

def load_donators():
    with open(DONATORS_FILE) as fd:
        data = yaml.safe_load(fd)
        for k,v in data["donators"].items():
            DONATORS[k.lower()] = v

@AsyncLRU(maxsize=1024, skip_args=1)
async def get_token_price(session, coin, dt):

    url = f"{COINGECKO}/coins/{coin}/history"

    params = {
        "date": dt.strftime("%d-%m-%Y"),
        "localization": "false",
    }

    headers = {"x-cg-demo-api-key": CG_APIKEY}

    async with session.get(
        url, params=params, headers=headers
    ) as response:
        response.raise_for_status()
        data = await response.json()

    return Decimal(data.get("market_data", {}).get(
        "current_price", {}).get("usd"))

TOKENS = {"coin":"KDA", "n_e595727b657fbbb3b8e362a05a7bb8d12865c1ff.kb-USDC": "USDC"}

async def get_kda_transfers(session, token, account):


    def tx_time(x) : return datetime.fromisoformat(x["blockTime"])
    params = {"limit": PAGE_SIZE, "token":token}

    url = ESTATS + account

    async with session.get(url, params=params) as response:
        response.raise_for_status()
        data = await response.json()
        for x in data:
            if  x["toAccount"] != account:
                continue

            if x['fromAccount'] in KADENA_ACCOUNTS:
                continue

            amount  = round(Decimal(x["amount"]))
            dt = tx_time(x)
            if token == "coin":
                price = await get_token_price(session, "kadena", dt)
            else:
                price = Decimal("1")
            value = round(amount*price)
            if value != Decimal("0"):
                yield {"date":tx_time(x),
                       "sender": x["fromAccount"],
                       "amount": amount,
                       "value_usd": value,
                       "token": TOKENS[token]}




async def get_eth_incoming(session, address):

    def tx_time(x) : return datetime.fromtimestamp(int(x["timeStamp"])).replace(tzinfo=timezone.utc)

    if address is not None:
        params = {"chainid": 1, "module": "account", "action": "tokentx", "address": address, "offset": PAGE_SIZE,"apikey": APIKEY, "sort":"desc"}


    async with session.get(ETHERSCAN, params=params) as response:
        response.raise_for_status()
        data = await response.json()
        if data.get("status","-1") != "1":
            print("Error from Etherscan")
            print(data)
            return

        for x in data["result"]:
            if  x["to"] != address.lower():
                continue
            sym = x["tokenSymbol"]
            if x["contractAddress"] == "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48":
                amount = round(Decimal(x["value"]) // 1000000)
                if amount != Decimal("0"):
                    yield {"date":tx_time(x),
                           "sender": x["from"],
                           "amount": amount,
                           "value_usd": amount,
                            "token": "USDC"}

            if x["contractAddress"] == "0xdac17f958d2ee523a2206206994597c13d831ec7":
                amount = round(Decimal(x["value"]) // 1000000)

                if amount != Decimal("0"):
                    yield {"date":tx_time(x),
                           "sender": x["from"],
                           "amount": amount,
                           "value_usd": amount,
                            "token": "USDT"}

    params = {"chainid": 1, "module": "account", "action": "txlist", "address": address, "offset": PAGE_SIZE,"apikey": APIKEY, "sort":"desc"}
    async with session.get(ETHERSCAN, params=params) as response:
        response.raise_for_status()
        data = await response.json()
        if data.get("status","-1") != "1":
            print("Error from Etherscan")
            return

        for x in data["result"]:
            if  x["to"] != address.lower():
                continue
            price = await get_token_price(session, "ethereum", tx_time(x))
            amount = round(Decimal(x["value"]) / Decimal("1000000000000000000"),6)
            if amount != Decimal("0"):
                yield {"date":tx_time(x),
                       "amount": amount,
                       "sender": x["from"],
                       "value_usd": amount*price,
                       "token": "ETH"}


async def amain():
    data = []
    async with ClientSession() as session:
        for acct in ETHEREUM_ACCOUNTS:
            async for x in get_eth_incoming(session, acct):
                data.append(x)

        for acct in KADENA_ACCOUNTS:
            for t in KADENA_TOKENS:
                async for x in get_kda_transfers(session, t, acct):
                    data.append(x)

    for d in data:
        d["sender"] = DONATORS.get( d["sender"].lower(), "Anoymous " + d["sender"][:5] + "...")

    data.sort(reverse=True, key=lambda x: x["date"])

    return data


if __name__ == "__main__":
    load_donators()
    data = asyncio.run(amain())
    with open(RESULTS_FILE, "w") as fd:
        json.dump(data,fd, default=str, indent=2, ensure_ascii=False)
