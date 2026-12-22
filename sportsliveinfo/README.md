# SportsLiveInfo Home Assistant App

> **Repository roles:** [SportsLiveInfo](https://github.com/jimmyfazz/SportsLiveInfo) is the public App source and installation repository; [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is PUBLIC daily data only. [Current status and evidence](../docs/CURRENT_STATUS.md).

**v0.3.50 · 22 December 2026.** The app:
- collects sporting events and TV guides on your Home Assistant;
- links live sport to channels, best channel first, with channel hints for B1G;
- publishes a public feed (`sli/1.7` with scores on, otherwise `sli/1.6`; owner-approved sources only) and an optional private feed for your own TVs: yesterday's history, display state (live, finished, upcoming), league standings, team crest and competition logo references, event metadata, channel hints and explicit venue facts with field-level source IDs;
- publishes a channel dictionary B1G uses to identify provider channels, with optional world regions;
- reads the API-Sports live board for core-tier events within a daily call budget, and tells you in Home Assistant when that budget is used up.
- reports sport/source detail coverage locally, and displays additional collected football and cricket match context when the configured providers supply it; the private event page also filters by source and missing detail, and summarizes competitions in the filtered window.
- puts the Premier League and Champions League first: complete rounds, whole-season fixtures and results, grounds, badges and faster live updates;
- says whether each event is on UK television;
- publishes, for every event with a confirmed start, when to look for it in the viewer's own guide, and why no channel is known when there is none;
- adds a reason-specific local filter for broadcast-match gaps on the private Sports events page.
- aligns local team/player statistics to identified participants, labels source-local player IDs and avoids guessing when identity or side order is ambiguous. Tennis summary stats are read only when already embedded in the existing live-board response.

Every guide source is off until you switch it on, and guide programme data is never published publicly.

[SportsLiveInfo](https://github.com/jimmyfazz/SportsLiveInfo) is the **public App source and installation repository**. [LiveSports-EPG](https://github.com/jimmyfazz/LiveSports-EPG) is the **public daily-feed repository**, not an App installer. Use the installation or in-place local update steps as described in [installation and use](DOCS.md).

The offline test suite runs in CI on every change. Device acceptance in B1G is still to come. See [current status](../docs/CURRENT_STATUS.md) and [changelog](CHANGELOG.md).
