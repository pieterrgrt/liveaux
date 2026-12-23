"""The sources liveaux uses, with their licences: the list on /sources/ and on the privacy page.

Each licence is what the source's own page says (`terms`), checked on 23 December 2026.
"""

from django.conf import settings

from .providers import igdb_configured

CC_BY_SA = ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/")
CC_BY_NC_SA = ("CC BY-NC-SA 3.0", "https://creativecommons.org/licenses/by-nc-sa/3.0/")
CC0 = ("CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/")


def used_sources():
    """[{"name", "url", "use", "licences": [(text before it, (name, url))], "note", "terms"}]. TMDB and IGDB only
    when their key is set: without one liveaux never contacts them."""
    sources = [
        {
            "name": "TVmaze",
            "url": "https://www.tvmaze.com/",
            "use": "Series: title, years, channel, makers, genres, summary (shortened), episodes, average rating and poster.",
            "licences": [("", CC_BY_SA)],
            "terms": "https://www.tvmaze.com/api#licensing",
        },
        {
            "name": "Wikipedia",
            "url": "https://en.wikipedia.org/",
            "use": "Films, anime, manga and games: the start of the English article as a summary, shortened. "
            "The title's page links to the article.",
            "licences": [("", CC_BY_SA)],
            "terms": "https://en.wikipedia.org/wiki/Wikipedia:Reusing_Wikipedia_content",
        },
        {
            "name": "Wikimedia Commons",
            "url": "https://commons.wikimedia.org/",
            "use": "Films, anime, manga and games: a picture, resized.",
            "licences": [],
            "note": "Differs per picture. The title's page names the maker and the licence and links to the file.",
            "terms": "https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia",
        },
        {
            "name": "Wikidata",
            "url": "https://www.wikidata.org/",
            "use": "Films, anime, manga and games: title, year, makers, genres and length. "
            "For every kind: review scores and links to other sites.",
            "licences": [("", CC0)],
            "terms": "https://www.wikidata.org/wiki/Wikidata:Licensing",
        },
        {
            "name": "MusicBrainz",
            "url": "https://musicbrainz.org/",
            "use": "Albums: title, artist, release date, short note, tracks, length, genres and average rating.",
            "licences": [("", CC0), ("genres and ratings: ", CC_BY_NC_SA)],
            "terms": "https://musicbrainz.org/doc/MusicBrainz_Database",
        },
        {
            "name": "Cover Art Archive",
            "url": "https://coverartarchive.org/",
            "use": "Albums: the cover.",
            "licences": [],
            "note": "No open licence: covers are copyrighted by their respective owners.",
            "terms": "https://coverartarchive.org/",
        },
        {
            "name": "Open Library",
            "url": "https://openlibrary.org/",
            "use": "Books: title, author, year, subjects, pages, description, cover, average rating "
            "and how many people read it.",
            "licences": [],
            "note": "No licence stated. The Internet Archive, which runs it, asserts no rights of its own; "
            "others may have rights.",
            "terms": "https://openlibrary.org/developers/licensing",
        },
        {
            "name": "Apple Podcasts",
            "url": "https://podcasts.apple.com/",
            "use": "Podcasts: name, maker, genres and number of episodes, with a link. No cover.",
            "licences": [],
            "note": "No open licence: Apple's terms for its search API apply.",
            "terms": "https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/"
            "iTuneSearchAPI/index.html",
        },
    ]
    if settings.TMDB_API_KEY:
        sources.append(
            {
                "name": "TMDB",
                "url": "https://www.themoviedb.org/",
                "use": "Films and series: title, dates, makers, genres, length, summary, episodes, user score and poster.",
                "licences": [],
                "note": "No open licence: TMDB's terms for its API apply.",
                "terms": "https://www.themoviedb.org/api-terms-of-use",
            }
        )
    if igdb_configured():
        sources.append(
            {
                "name": "IGDB",
                "url": "https://www.igdb.com/",
                "use": "Games: title, release date, developer, genres, summary, ratings and cover.",
                "licences": [],
                "note": "No open licence: the Twitch Developer Services Agreement applies.",
                "terms": "https://legal.twitch.com/legal/developer-agreement/",
            }
        )
    return sources
