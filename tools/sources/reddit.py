"""Reddit via ``praw`` (needs a free 'script' app; skipped when keys are missing)."""
from __future__ import annotations

import config
from agents.schemas import RawSignal
from tools.sources.base import Source

SUBREDDITS = ("india", "bangalore", "mumbai", "delhi", "IndianMemeTemplates", "IndianDankMemes")
PER_SUB = 10


def fetch() -> list[RawSignal]:
    import praw

    reddit = praw.Reddit(client_id=config.REDDIT_CLIENT_ID, client_secret=config.REDDIT_CLIENT_SECRET,
                         user_agent=config.REDDIT_USER_AGENT, check_for_async=False)
    reddit.read_only = True
    out: list[RawSignal] = []
    from core.brand import load_brand

    for sub in (*SUBREDDITS, *load_brand().trend_communities):
        for post in reddit.subreddit(sub).top(time_filter="day", limit=PER_SUB):
            if post.over_18 or post.stickied:
                continue
            out.append(RawSignal(source="reddit", title=post.title, detail=f"r/{sub}",
                                 metric=f"{post.score} upvotes, {post.num_comments} comments",
                                 url=f"https://reddit.com{post.permalink}"))
    return out


SOURCE = Source(name="reddit", label="👽 Reddit", fetch=fetch,
                required=("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET"),
                how_to_enable="create a free 'script' app at reddit.com/prefs/apps")
