#!/usr/bin/env uv run
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///

"""Generate a direct Pokémon GO offer redemption URL for a promo code."""

import argparse
from urllib.parse import quote


def get_redemption_url(code: str) -> str:
    """Return the Pokémon GO offer redemption URL for the given promo code."""
    base_url = "https://store.pokemongo.com/offer-redemption"
    formatted_code = quote(code.strip())
    return f"{base_url}?passcode={formatted_code}"


def main():
    """Parse CLI arguments and print the formatted redemption URL."""
    parser = argparse.ArgumentParser(description="Generate a direct Pokémon GO offer redemption URL for a promo code.")
    parser.add_argument("code", help="The Pokémon GO promo code to format")

    args = parser.parse_args()
    url = get_redemption_url(args.code)
    print(url)


if __name__ == "__main__":
    main()
