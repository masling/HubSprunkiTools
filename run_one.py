#!/usr/bin/env python3
"""Process a single game by slug. Useful for testing."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from db import get_game_by_slug
from lib.pipeline import process_game

def main():
    args = [arg for arg in sys.argv[1:] if arg != "--force"]
    force = "--force" in sys.argv[1:]
    if len(args) != 1:
        print("Usage: python3 run_one.py <slug> [--force]")
        print("Example: python3 run_one.py sprunki-pyramixed-but-agents --force")
        sys.exit(1)

    slug = args[0]
    game = get_game_by_slug(slug)
    if not game:
        print(f"Game not found in queue: {slug}")
        print("Run 'python3 import_games.py' first to import from Excel.")
        sys.exit(1)

    game_dict = dict(game)
    print(f"Processing: {game_dict['title']} ({slug})")
    print(f"PayURL: {game_dict['payurl']}")
    print()

    ok, error = process_game(game_dict, force=force)
    if ok is True:
        print("\nSuccess!")
    elif ok is None:
        print(f"\nSkipped: {getattr(error, 'reason', error)}")
    else:
        print(f"\nFailed: {error}")
        sys.exit(1)

if __name__ == "__main__":
    main()
