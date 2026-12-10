from dataclasses import replace

from trawl.catalogue.framework import FrameworkEntry
from trawl.catalogue.launcher import LinkFilters, links_for
from trawl.catalogue.overlay import OverlayEntry
from trawl.detect import detect

GITHUB = FrameworkEntry(
    name="GitHub",
    url="https://github.com/",
    category_path=("Username", "Username Search"),
    description=None,
    status="live",
    pricing="free",
    opsec="passive",
    registration=False,
    api=None,
    local_install=None,
    deprecated=False,
    input="Username",
)
TEMPLATE = OverlayEntry(
    match_url=GITHUB.url,
    match_name=None,
    query_template={"username": "https://github.com/{value}"},
    extra=None,
    credit_author=None,
    credit_license=None,
)


def test_overlay_template_fills_and_quotes():
    links = links_for(detect("a b/c", forced="username"), [GITHUB], [TEMPLATE], LinkFilters())

    assert links[0].url == "https://github.com/a%20b%2Fc"
    assert links[0].filled
    assert links[0].paste_hint is None


def test_unfilled_link_has_paste_hint():
    [link] = links_for(detect("torvalds"), [GITHUB], [], LinkFilters())

    assert link.url == GITHUB.url
    assert not link.filled
    assert "torvalds" in link.paste_hint


def test_filters_free_and_no_signup():
    entries = [
        GITHUB,
        replace(GITHUB, name="Paid", pricing="paid"),
        replace(GITHUB, name="Signup", registration=True),
        replace(GITHUB, name="Unknown signup", registration=None),
    ]

    links = links_for(detect("torvalds"), entries, [], LinkFilters(free_only=True, no_signup=True))

    assert [link.name for link in links] == ["GitHub"]


def test_dead_hidden_by_default():
    entries = [
        GITHUB,
        replace(GITHUB, name="Down", status="down"),
        replace(GITHUB, name="Defunct", status="defunct"),
        replace(GITHUB, name="Deprecated", deprecated=True),
    ]

    assert len(links_for(detect("torvalds"), entries, [], LinkFilters())) == 1
    assert len(links_for(detect("torvalds"), entries, [], LinkFilters(include_dead=True))) == 4


def test_url_target_includes_domain_entries():
    domain_site = replace(GITHUB, name="Certificate Search", category_path=("Domain Name",))
    url_site = replace(GITHUB, name="Archive", category_path=("Archives",))
    domain_template = replace(TEMPLATE, match_url=None, match_name="Certificate Search",
                              query_template={"domain": "https://certificates.example.com/?q={value}"})
    url_template = replace(TEMPLATE, match_url=None, match_name="Archive",
                           query_template={"url": "https://archive.example.com/?q={value}"})

    links = links_for(detect("https://example.com/path"), [domain_site, url_site],
                      [domain_template, url_template], LinkFilters())

    assert [(link.name, link.url) for link in links] == [
        ("Archive", "https://archive.example.com/?q=https%3A%2F%2Fexample.com%2Fpath"),
        ("Certificate Search", "https://certificates.example.com/?q=example.com"),
    ]


def test_overlay_only_entry_appears_with_credit():
    extra = replace(TEMPLATE, match_url=None, extra=GITHUB,
                    credit_author="GitHub", credit_license="Site terms")

    [link] = links_for(detect("torvalds"), [], [extra], LinkFilters())

    assert link.name == "GitHub"
    assert link.source == "overlay"
    assert extra.credit_author == "GitHub"
    assert extra.credit_license == "Site terms"


def test_launcher_skips_non_web_urls():
    bookmarklet = replace(GITHUB, url="javascript:void(0)")

    assert links_for(detect("torvalds"), [bookmarklet], [], LinkFilters()) == []

def test_ethereum_template_keeps_homepage_for_bitcoin():
    explorer = replace(
        GITHUB, name="Etherscan", url="https://etherscan.io/",
        category_path=("Blockchain & Cryptocurrency",), input="Ethereum address",
    )
    template = replace(
        TEMPLATE, match_url=explorer.url, query_template={"crypto": explorer.url + "address/{value}"},
    )
    target = detect("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq")

    [link] = links_for(target, [explorer], [template], LinkFilters())

    assert not link.filled
    assert link.url == explorer.url
