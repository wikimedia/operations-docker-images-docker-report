import argparse
import io
from datetime import date
from unittest import mock

import pytest

from docker_report import registryctl


def test_parse_args_list_images():
    options = registryctl.parse_args(["--silent", "list-images", "httpbin.org"])
    assert options.registry == "httpbin.org"
    assert options.silent
    assert options.select == "*"


def test_parse_args_list_tags():
    options = registryctl.parse_args(["list-tags", "httpbin.org/foobar"])
    assert options.registry == "httpbin.org"
    assert options.select == "*"
    assert options.image_name == "foobar"


def test_parse_args_delete_tags():
    options = registryctl.parse_args(["delete-tags", "httpbin.org:666/foo/bar:2018*"])
    assert options.registry == "httpbin.org:666"
    assert options.select == "2018*"
    assert options.image_name == "foo/bar"


@mock.patch("docker_report.registry.browser.RegistryBrowser")
def test_list_images(base_mocker):
    browser = base_mocker.return_value
    browser.name_filters = []
    browser.image_filters = []
    browser.get_image_tags.return_value = {"a": ["b", "c"]}
    registryctl.list_images("httpbin.org", "b*")
    assert len(browser.name_filters) == 1
    assert browser.name_filters[0]("b")
    assert not browser.name_filters[0]("c")
    assert browser.tag_filters[0]("b")


@mock.patch("sys.stdout", new_callable=io.StringIO)
def test_list_tags(fake_stdout):
    with mock.patch("docker_report.registry.operations.RegistryOperations") as base_mocker:
        ops = base_mocker.return_value
        # Last tag is a fake sha1 to check it doesn't appear in the output.
        ops.get_tags_for_image.return_value = [
            "foo",
            "foobar",
            "boofar",
            "926952c71ed2b5a94c1b9d52adf70129dfcb4bar",
        ]
        registryctl.list_tags("httpbin.org", "test", "*bar")
    assert "  - foobar" in fake_stdout.getvalue()
    assert "boofar" not in fake_stdout.getvalue()
    assert "926952c71ed2b5a94c1b9d52adf70129dfcb4bar" not in fake_stdout.getvalue()


@mock.patch("docker_report.registry.operations.RegistryOperations")
def test_delete_tags_force(base_mocker):
    ops = base_mocker.return_value
    ops.get_tags_for_image.return_value = ["foo", "foobar"]
    ops.delete_images.return_value = (["foo"], ["foobar"], [])
    # Even if images fail, exit code is always 0 with force.
    registryctl.delete_tags("httpbin.org", "test", "foo*", True)
    ops.delete_images.assert_called_with("test", ["foo", "foobar"])


@mock.patch("docker_report.registry.operations.RegistryOperations")
def test_delete_tags(base_mocker):
    ops = base_mocker.return_value
    ops.get_tags_for_image.return_value = ["foo", "foobar", "boofar"]
    ops.delete_images.return_value = (["foo"], ["foobar"], [])
    with mock.patch("builtins.input") as i:
        i.return_value = "y"
        with pytest.raises(registryctl.RegistryError):
            registryctl.delete_tags("httpbin.org", "test", "foo*", False)
    ops.get_tags_for_image.assert_called_with("test")
    ops.delete_images.assert_called_with("test", ["foo", "foobar"])


@pytest.mark.parametrize(
    "tag,expected",
    [
        ("2021-03-04-123456-production", date(2021, 3, 4)),
        ("20210304", date(2021, 3, 4)),
        ("2021_03_04", date(2021, 3, 4)),
        ("1.2.3-20210304", date(2021, 3, 4)),
        ("latest", None),
        # Not a valid date, so it must not be mistaken for one.
        ("2021-13-04", None),
        # A longer run of digits is not a date.
        ("build-202103041", None),
        # The first match isn't a date, but the second one is.
        ("2021-99-99-20210304", date(2021, 3, 4)),
    ],
)
def test_date_from_tag(tag, expected):
    assert registryctl.date_from_tag(tag) == expected


def test_parse_date():
    assert registryctl.parse_date("2021-03-04") == date(2021, 3, 4)
    assert registryctl.parse_date("20210304") == date(2021, 3, 4)
    with pytest.raises(argparse.ArgumentTypeError):
        registryctl.parse_date("pink-unicorn")


@pytest.mark.parametrize(
    "datestr,expected",
    [
        ("3 weeks", date(2021, 3, 4)),
        ("1 week", date(2021, 3, 18)),
        ("10 days", date(2021, 3, 15)),
        ("1day", date(2021, 3, 24)),
        (" 2 Weeks ", date(2021, 3, 11)),
        ("1 month", date(2021, 2, 23)),
        ("2 months", date(2021, 1, 24)),
        ("1 year", date(2020, 3, 25)),
    ],
)
@mock.patch("docker_report.registryctl.date")
def test_parse_date_relative(fake_date, datestr, expected):
    fake_date.today.return_value = date(2021, 3, 25)
    assert registryctl.parse_date(datestr) == expected


@pytest.mark.parametrize("datestr", ["3 fortnights", "weeks", "-3 weeks", "3 weeks ago"])
def test_parse_date_relative_invalid(datestr):
    with pytest.raises(argparse.ArgumentTypeError):
        registryctl.parse_date(datestr)


def test_parse_args_delete_tags_older_than():
    options = registryctl.parse_args(["delete-tags", "--older-than", "2021-03-04", "httpbin.org/foo/bar:*"])
    assert options.older_than == date(2021, 3, 4)
    # Without the flag, no date filtering is performed.
    options = registryctl.parse_args(["delete-tags", "httpbin.org/foo/bar:*"])
    assert options.older_than is None


def test_older_than_filter():
    is_older = registryctl.OlderThanFilter(date(2021, 3, 4))
    assert is_older("2021-03-03-production")
    # The limit date itself is not older than itself.
    assert not is_older("2021-03-04-production")
    assert not is_older("2021-03-05-production")
    # Tags without a date are never selected.
    assert not is_older("latest")
    assert is_older.undated == {"latest"}
    assert is_older.too_recent == {"2021-03-04-production", "2021-03-05-production"}
    assert is_older.rejected == 3


def test_older_than_filter_counts_tags_once():
    """The filter runs twice per invocation, so rejections must not be counted twice."""
    is_older = registryctl.OlderThanFilter(date(2021, 3, 4))
    for _ in range(2):
        assert not is_older("latest")
        assert not is_older("2021-03-05-production")
    assert is_older.rejected == 2


def test_older_than_filter_explain():
    is_older = registryctl.OlderThanFilter(date(2021, 3, 4))
    assert is_older.explain() == ""
    is_older("latest")
    assert is_older.explain() == "1 with no date in the tag"
    is_older("2021-03-05-production")
    assert is_older.explain() == "1 with no date in the tag, 1 not old enough"


def test_parse_args_delete_tags_keep_latest():
    options = registryctl.parse_args(["delete-tags", "-f", "--keep-latest-n-images", "3", "httpbin.org/foo/bar:*"])
    assert options.keep_latest_n_images == 3
    # Without the flag, nothing is protected.
    options = registryctl.parse_args(["delete-tags", "-f", "httpbin.org/foo/bar:*"])
    assert options.keep_latest_n_images is None


def test_parse_args_keep_latest_without_force():
    """The guardrail is not tied to --force: it also trims the confirmation prompt."""
    options = registryctl.parse_args(["delete-tags", "--keep-latest-n-images", "3", "httpbin.org/foo/bar:*"])
    assert options.keep_latest_n_images == 3
    assert options.force is False


@pytest.mark.parametrize("value", ["-1", "a few"])
def test_parse_args_keep_latest_rejects_invalid_values(value):
    """A negative count would protect the tags from the wrong end of the list."""
    with pytest.raises(SystemExit) as exc_info:
        registryctl.parse_args(
            [
                "delete-tags",
                "-f",
                "--keep-latest-n-images",
                value,
                "httpbin.org/foo/bar:*",
            ]
        )
    assert exc_info.value.code == 2


@pytest.mark.parametrize(
    "tags,expected",
    [
        # The date in the tag is what ranks them, not the rest of the tag.
        (
            ["2021-03-05-aaaaaa", "2021-03-04-zzzzzz"],
            ["2021-03-05-aaaaaa", "2021-03-04-zzzzzz"],
        ),
        # Same day: the tag name breaks the tie, which orders by time of the day.
        (
            ["2021-03-04-091500", "2021-03-04-174500"],
            ["2021-03-04-174500", "2021-03-04-091500"],
        ),
        # Tags with no date in them rank as the oldest ones.
        (["latest", "2021-03-04-aaaaaa"], ["2021-03-04-aaaaaa", "latest"]),
        (["latest", "stable"], ["stable", "latest"]),
    ],
)
def test_sort_tags_newest_first(tags, expected):
    assert registryctl.sort_tags_newest_first(tags) == expected


def test_keep_latest_filter():
    tags = ["2021-03-02-aaaaaa", "2021-03-03-bbbbbb", "2021-03-05-cccccc", "latest"]
    keep = registryctl.KeepLatestFilter(tags, 2)
    assert keep.protected == ["2021-03-05-cccccc", "2021-03-03-bbbbbb"]
    assert not keep("2021-03-05-cccccc")
    assert not keep("2021-03-03-bbbbbb")
    assert keep("2021-03-02-aaaaaa")
    assert keep("latest")


def test_keep_latest_filter_more_than_available():
    """Asking to keep more tags than there are protects all of them."""
    keep = registryctl.KeepLatestFilter(["2021-03-02-aaaaaa", "2021-03-02-aaaaaa"], 10)
    assert keep.protected == ["2021-03-02-aaaaaa"]
    assert not keep("2021-03-02-aaaaaa")


def test_all_of():
    assert registryctl.all_of([]) is None
    is_a = mock.Mock(return_value=True)
    assert registryctl.all_of([is_a]) is is_a
    is_b = mock.Mock(return_value=False)
    combined = registryctl.all_of([is_a, is_b])
    assert combined is not None
    assert not combined("tag")
    # The second filter never sees a tag the first one has already rejected.
    assert not registryctl.all_of([is_b, is_a])("other-tag")
    is_a.assert_called_once_with("tag")


@mock.patch("sys.stdout", new_callable=io.StringIO)
@mock.patch("docker_report.registry.operations.RegistryOperations")
def test_delete_tags_keep_latest_confirmation(base_mocker, fake_stdout):
    """Without --force, the kept tags are reported and left out of the prompt."""
    tags = [
        "2021-03-01-aaaaaa",
        "2021-03-02-bbbbbb",
        "2021-03-03-cccccc",
    ]
    ops = base_mocker.return_value
    ops.get_tags_for_image.return_value = tags
    with mock.patch("builtins.input") as i:
        i.return_value = "n"
        registryctl.delete_tags("httpbin.org", "test", "*", False, keep_latest=1)
    assert i.call_count == 1
    out = fake_stdout.getvalue()
    assert "Keeping the 1 most recent tag for image httpbin.org/test: 2021-03-03-cccccc." in out
    prompt = out.split("We're about to delete the following tags")[1]
    assert "2021-03-01-aaaaaa" in prompt
    assert "2021-03-02-bbbbbb" in prompt
    assert "2021-03-03-cccccc" not in prompt
    # The tags are looked up once, not once per use.
    assert ops.get_tags_for_image.call_count == 1
    assert ops.delete_images.call_count == 0


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_delete_tags_keep_latest(m):
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(
            [
                "delete-tags",
                "-f",
                "--older-than",
                "20210304",
                "--keep-latest-n-images",
                "3",
                "httpbin.org/foo/bar:*",
            ]
        )
    m.assert_called_with(
        "httpbin.org",
        "foo/bar",
        "*",
        True,
        configfile=None,
        older_than=date(2021, 3, 4),
        keep_latest=3,
    )
    assert exc_info.value.code == 0


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_delete_tags_keep_latest_without_force(m):
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["delete-tags", "--keep-latest-n-images", "3", "httpbin.org/foo/bar:*"])
    m.assert_called_with(
        "httpbin.org",
        "foo/bar",
        "*",
        False,
        configfile=None,
        older_than=None,
        keep_latest=3,
    )
    assert exc_info.value.code == 0


@mock.patch("docker_report.registryctl.list_images")
def test_main_list_images(m):
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["list-images", "--select", "*foobar*", "httpbin.org"])
    m.assert_called_with("httpbin.org", "*foobar*", configfile=None)
    assert exc_info.value.code == 0


@mock.patch("docker_report.registryctl.list_tags")
def test_main_list_tags(m):
    m.side_effect = registryctl.RegistryError("fail")
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["--silent", "list-tags", "httpbin.org/foo/bar:1.*"])
    m.assert_called_with("httpbin.org", "foo/bar", "1.*", configfile=None)
    assert exc_info.value.code == 2


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_delete_tags(m):
    m.side_effect = Exception("unicorns!")
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["delete-tags", "--force", "httpbin.org/foo/bar:1.*"])
    m.assert_called_with(
        "httpbin.org",
        "foo/bar",
        "1.*",
        True,
        configfile=None,
        older_than=None,
        keep_latest=None,
    )
    assert exc_info.value.code == 1


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_delete_tags_older_than(m):
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["delete-tags", "-f", "--older-than", "20210304", "httpbin.org/foo/bar:*"])
    m.assert_called_with(
        "httpbin.org",
        "foo/bar",
        "*",
        True,
        configfile=None,
        older_than=date(2021, 3, 4),
        keep_latest=None,
    )
    assert exc_info.value.code == 0


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_delete_tags_bad_date(m):
    """An invalid --older-than value is rejected by argparse."""
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(["delete-tags", "-f", "--older-than", "yesterday", "httpbin.org/foo/bar:*"])
    assert exc_info.value.code == 2
    assert m.call_count == 0


@mock.patch("docker_report.registryctl.delete_tags")
def test_main_credentials(m):
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main(
            [
                "--credentials",
                "/nonexistent/config.json",
                "delete-tags",
                "-f",
                "httpbin.org/foo:1.*",
            ]
        )
    m.assert_called_with(
        "httpbin.org",
        "foo",
        "1.*",
        True,
        configfile="/nonexistent/config.json",
        older_than=None,
        keep_latest=None,
    )
    assert exc_info.value.code == 0


@mock.patch("docker_report.registryctl.parse_args")
def test_main_unimplemented_action(m):
    m.return_value = argparse.Namespace(action="pinkunicorn", debug=True, silent=False)
    with pytest.raises(SystemExit) as exc_info:
        registryctl.main()
    assert exc_info.value.code == 3
