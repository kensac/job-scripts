"""Fit a person's taste model (core.taste).

`train_taste` fits one person's model. It is asked for by the For you page
when the person has none or theirs is a day old, and once a day for everyone
who has one, so a model follows what its person applies to.
"""

from __future__ import annotations

import asyncio
from typing import Any

from api import embedding_settings, user_settings
from api.config_keys.boards import RECOMMENDATION_WINDOW_DAYS
from api.queue import enqueue, release_dedupe_key
from core import taste, tech_scope
from tasks.runtime import set_progress


async def handle_train_taste(task_id: int, payload: dict[str, Any]) -> None:
    user_id = int(payload["user_id"])
    if user_settings.for_you_scope(user_id) is None:
        # Asked for before the person chose to rank nothing. The key is
        # released, so turning the scope back on the same day can ask again.
        release_dedupe_key(task_id)
        set_progress(task_id, 0, 0, f"user {user_id}'s For you ranks nothing")
        return
    window = RECOMMENDATION_WINDOW_DAYS.read()
    # The scope is fitted and scored only while an administrator's For you
    # ranks it, so a scope just turned back on can find it missing, or
    # postings from the pause unscored. The taste model is fitted against
    # in-scope postings and stands for the day, so the scope is brought up to
    # date first: refitted if no model is recent, and scored, which writes
    # only the rows that change.
    model = embedding_settings.endpoint().model
    set_progress(task_id, 0, 1, "bringing the tech scope up to date first")
    if await asyncio.to_thread(tech_scope.stale, model):
        await asyncio.to_thread(tech_scope.train, window, model)
    await asyncio.to_thread(tech_scope.score, window, model)
    set_progress(task_id, 0, 1, f"fitting user {user_id}'s taste model")
    stored = await asyncio.to_thread(taste.train, user_id, window, model)
    evaluation = stored["evaluation"]
    set_progress(
        task_id,
        1,
        1,
        f"taste model {stored['id']}: {evaluation['held_out_in_top_share']:.0%} of held-out "
        f"applications in the top {evaluation['top_share']:.0%}",
        extra=stored,
    )
    # The ranking the For you page reads, recomputed with the new model.
    enqueue(
        "rank_for_you",
        {"user_id": user_id, "model_id": stored["id"]},
        dedupe_key=f"rank-for-you:{user_id}:model-{stored['id']}",
    )
