# Highlightly private match detail and clip extension

**Status:** work in progress on `codex/highlightly-sli`; this documents an optional extension for the owner's private SLI-to-KIPTV path. SLI is an internal data component of the same privately owned app. This is not third-party supply. The extension is not part of the public `sli/1.x` event schema.

## Scope

SLI collects football fixtures through Highlightly's All Sports API and may make up to eight additional match-by-ID requests per UTC day. These detail calls count against the same 80-request/day SLI cap as fixture requests. The request is scheduled and cached; it is not a live polling service. Highlightly remains disabled by default, and the key stays in Home Assistant configuration.

The reader-facing event properties are `highlightly_detail` and `highlightly_highlights`. They are emitted only in the owner's private SLI-to-KIPTV feed and only for an event contributed by Highlightly. The public feed never receives them. Existing public event schemas and their golden fixtures are unchanged. The provider clarification email is not a prerequisite for this same-app path; public/third-party export remains separately gated. Existing readers may ignore these unknown fields; a TV reader must add explicit support before it can display them.

## Shape

```json
{
  "source": "Highlightly",
  "match_id": "1002433681",
  "available": true,
  "observed_at": "2026-12-06T12:34:56Z",
  "venue": {
    "name": "Example Stadium",
    "city": "Example City",
    "country": "England",
    "capacity": 60000
  },
  "referee": {"name": "Example Official", "nationality": "England"},
  "statistics": [
    {"team": "Example FC", "values": [{"name": "Shots accuracy", "value": 0.62}]}
  ],
  "events": [
    {"type": "Goal", "time": "45+1", "team": "Example FC", "player": "Example Player", "assist": "Example Teammate"}
  ],
  "shots": [
    {"team": "Example FC", "time": "3'", "player": "Example Player", "outcome": "Missed", "target": "High Right"}
  ],
  "top_players": [
    {"team": "Example FC", "name": "Example Player", "position": "Midfielder", "statistics": [{"name": "Shots On Target", "value": 2}]}
  ]
}
```

The sample values above are illustrative, not a captured provider response. Optional properties and arrays are omitted when Highlightly does not return usable values. Numeric values remain numeric. Venue capacity is included only when it parses as an integer in the accepted range. Provider names and event labels are retained as reported; the reader must not infer team roles from a statistic's position in the response.

`available: false` means the match-by-ID request succeeded but returned none of the supported optional detail fields. `unavailable_fields` names supported sections that were absent from the successful response, so a reader can show an honest unavailable state for that section. A missing `highlightly_detail` property means no successful detail result is currently available (for example, the request has not run or failed); the reader should show a neutral unavailable state.

Highlights are a separate bounded field because a match can have clips without structured detail (or vice versa):

```json
{
  "source": "Highlightly",
  "match_id": "1002433681",
  "available": true,
  "coverage_limited": false,
  "observed_at": "2026-12-06T12:34:56Z",
  "clips": [
    {
      "title": "Example match recap",
      "verification": "VERIFIED",
      "source": "youtube",
      "channel": "Example Sports",
      "category": "match-highlights",
      "url": "https://www.youtube.com/watch?v=example"
    }
  ]
}
```

This is illustrative, not a captured provider response. The collector requests clips only for live/finished English Championship football, cricket or rugby matches: Highlightly documents Championship as the only covered one of the four configured English football competitions, and all cricket/rugby leagues as covered on Free. Basketball is excluded because its free-tier competition exclusions have not been encoded. The shared lane is limited to eight clip requests per UTC day under the same 80-request/day provider cap. Only clips labelled `VERIFIED` are retained; unverified clips are omitted. Clip URLs are retained only when HTTPS; thumbnails/images are discarded. `source`, channel, category and verification label are kept when returned. A URL is a reported link, not a guarantee of playability, embed support, copyright ownership, or regional availability; Basic/Free does not include geo-restriction lookup. No verified clip means `available: false`; missing `highlightly_highlights` means no successful lookup exists yet.

## Data deliberately excluded

- API keys, request URLs, raw response bodies and arbitrary unknown fields.
- Predictions/odds, news URLs and images, provider logos, and all clip thumbnails/images.
- Separate lineup, player profile, highlight or geo-restriction requests.
- Any content in the public feed.

The fixture mapper supports football, cricket, rugby and basketball using their separately documented match shapes. Cricket is multi-day and its innings notation is preserved in the private `highlightly_score_display` object rather than being misrepresented as two numeric scores; basketball quarter/overtime strings are preserved in `highlightly_period_scores`. Only football detail hydration is enabled. The bounded highlights lane covers free-plan eligible Championship football, cricket and rugby matches; F1 remains on Jolpica/OpenF1 and boxing remains on Open Boxing because Highlightly does not document those sport prefixes. The free plan's geo-restriction limits are not bypassed; a returned clip link is not a guarantee of playback.

## Reader behavior

Show the detail source and `observed_at`. Render only properties that are present. Treat `available: false` or a missing property as unavailable, never as zero or an inferred fact. Keep the event's main fixture status and score governed by the existing SLI rules and score approvals. Older readers can ignore this optional object.

## Evidence and validation

The field mappings follow Highlightly's public [football match-by-ID](https://highlightly.net/football-api/documentation/matches/by-id/), [cricket matches](https://highlightly.net/cricket-api/documentation/matches/), [basketball matches](https://highlightly.net/basketball-api/documentation/matches/), [rugby matches](https://highlightly.net/rugby-api/documentation/matches/), and [All Sports endpoint coverage](https://highlightly.net/sport-api/documentation/coverage/) documentation. The examples are OpenAPI examples, not captured live responses. No Highlightly key was supplied; authenticated requests and a live TV-reader round trip have not been run. See [implementation progress](IMPLEMENTATION_PROGRESS.md) for current build and verification status.
