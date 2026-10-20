from pathlib import Path

import pytest
from sqlalchemy import Engine, select

from overture.audit.runner import run_audit
from overture.changes import engine as cs
from overture.db.repositories import audit as repo
from overture.db.tables import AuditFinding, Track
from overture.library.scanner import scan
from overture.tagio.registry import read_tags
from tests.conftest import Library


def findings(engine: Engine, check: str | None = None) -> list[dict]:  # type: ignore[type-arg]
    with engine.connect() as conn:
        rows = conn.execute(select(AuditFinding).order_by(AuditFinding.id)).all()
    return [dict(r._mapping) for r in rows if check is None or r.check_name == check]


def pad(path: Path, **fields: str) -> None:
    """Write raw Vorbis comments, bypassing the validation that would strip the whitespace."""
    from mutagen.flac import FLAC

    f = FLAC(path)
    for k, v in fields.items():
        f[k] = v
    f.save()


def audit(engine: Engine, lib: Library) -> None:
    scan(engine, [lib.root])
    run_audit(engine)


def album(lib: Library, name: str, n: int, **common: object) -> list[Path]:
    return [
        lib.add(f"{name}/{i:02d}.flac", title=f"T{i}", track_number=i, album=name, **common)
        for i in range(1, n + 1)
    ]


def with_cover(paths: list[Path], color: str = "red") -> str:
    """Embed the same generated cover in every file; returns its id."""
    import io

    from PIL import Image

    from overture.artwork.store import get_store
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    out = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(out, "PNG")
    sha = get_store().put_validated(out.getvalue()).sha
    for p in paths:
        write_tags(p, TagPatch(path=p, set={"cover": sha}))
    return sha


def test_clean_library_has_no_blocking_findings(engine: Engine, library: Library) -> None:
    paths = album(
        library, "LP", 3, artists=["Band"], album_artists=["Band"], date="2001", genres=["Rock"]
    )
    with_cover(paths)
    audit(engine, library)
    assert findings(engine) == []


def test_missing_tags(engine: Engine, library: Library) -> None:
    library.add("bare.flac")
    library.add(
        "ok.flac", title="x", artists=["a"], album="l", track_number=1, date="2000", genres=["g"]
    )
    audit(engine, library)
    names = sorted(f["check_name"] for f in findings(engine))
    assert names == [
        "missing_album",
        "missing_artist",
        "missing_cover",
        "missing_cover",  # both files
        "missing_date",
        "missing_genre",
        "missing_title",
        "missing_track_number",
    ]
    errors = {f["check_name"] for f in findings(engine) if f["severity"] == "error"}
    assert errors == {"missing_title", "missing_artist"}


def test_whitespace_finding_and_fix_roundtrip(engine: Engine, library: Library) -> None:
    f = library.add(
        "a.flac",
        title="  Hello   World ",
        artists=[" Band "],
        album="LP",
        track_number=1,
        date="2000",
        genres=["G"],
    )
    audit(engine, library)
    (finding,) = findings(engine, "whitespace")
    assert "title" in finding["message"] and finding["fix"][0]["set"]["title"] == "Hello World"
    cs_id = _stage(engine, library, finding["id"])
    assert cs.apply(engine, cs_id).status == "applied"
    tags = read_tags(f)
    assert (tags.title, tags.artists) == ("Hello World", ["Band"])
    run_audit(engine)
    assert findings(engine, "whitespace") == []


def _stage(engine: Engine, lib: Library, finding_id: int) -> int:
    from overture.audit.fixes import stage_fixes

    with engine.connect() as conn:
        row = repo.get(conn, finding_id)
    return stage_fixes(engine, [row], [lib.root], label="fix")


def test_artist_spelling_uses_the_majority_spelling(engine: Engine, library: Library) -> None:
    for i in range(3):
        library.add(
            f"a/{i}.flac", title=f"t{i}", artists=["Beyoncé"], album="A", track_number=i + 1
        )
    odd = library.add("a/9.flac", title="t9", artists=["Beyonce"], album="A", track_number=9)
    audit(engine, library)
    (finding,) = findings(engine, "artist_spelling")
    assert "'Beyoncé' (3)" in finding["message"] and len(finding["fix"]) == 1
    cs.apply(engine, _stage(engine, library, finding["id"]))
    assert read_tags(odd).artists == ["Beyoncé"]


def test_a_tie_gets_a_finding_but_no_automatic_fix(engine: Engine, library: Library) -> None:
    library.add("a.flac", title="a", artists=["Bjork"], album="A", track_number=1)
    library.add("b.flac", title="b", artists=["Björk"], album="A", track_number=2)
    audit(engine, library)
    (finding,) = findings(engine, "artist_spelling")
    assert finding["fix"] is None


def test_album_consistency_flags_outliers(engine: Engine, library: Library) -> None:
    paths = album(
        library, "LP", 4, artists=["Band"], album_artists=["Band"], date="1999", genres=["g"]
    )
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    write_tags(paths[3], TagPatch(path=paths[3], set={"date": "2005"}))
    audit(engine, library)
    (finding,) = findings(engine, "album_consistency")
    assert "date varies" in finding["message"] and len(finding["track_ids"]) == 1
    cs.apply(engine, _stage(engine, library, finding["id"]))
    assert read_tags(paths[3]).date == "1999"


def test_track_number_problems(engine: Engine, library: Library) -> None:
    common = {
        "album": "LP",
        "artists": ["B"],
        "album_artists": ["B"],
        "date": "2000",
        "genres": ["g"],
    }
    library.add("1.flac", title="a", track_number=1, track_total=4, **common)
    library.add("2.flac", title="b", track_number=1, track_total=4, **common)  # duplicate number
    library.add("4.flac", title="d", track_number=6, track_total=4, **common)  # gap + over total
    audit(engine, library)
    msgs = [f["message"] for f in findings(engine, "track_numbers")]
    assert any("appears 2 times" in m for m in msgs)
    assert any("missing track" in m for m in msgs)
    assert any("exceeds total 4" in m for m in msgs)


def test_duplicates(engine: Engine, library: Library) -> None:
    for name in ("a/1.flac", "b/1 copy.flac"):
        library.add(
            name,
            title="Same Song",
            artists=["X"],
            album="LP",
            track_number=1,
            album_artists=["X"],
            date="2000",
            genres=["g"],
        )
    audit(engine, library)
    (finding,) = findings(engine, "duplicates")
    assert len(finding["track_ids"]) == 2 and "2 copies" in finding["message"]


def test_invalid_date_is_detected_and_fixed_when_unambiguous(engine: Engine) -> None:
    from overture.audit.checks import Row
    from overture.audit.checks.dates import InvalidDate, suggest

    assert suggest("2019/5/1") == "2019-05-01" and suggest("2019.05") == "2019-05"
    assert suggest("2019-13-01") is None and suggest("spring 2019") is None
    check = InvalidDate()
    row = lambda d: Row(1, "/p", "/", "k", "a", {"date": d})  # noqa: E731
    (f,) = check.observe(row("2019/5/1"))
    assert f.fix and f.fix[0]["set"] == {"date": "2019-05-01"}
    (g,) = check.observe(row("whenever"))
    assert g.fix is None
    assert list(check.observe(row("2019-05-01"))) == [] and list(check.observe(row(None))) == []  # type: ignore[arg-type]


def test_dismissals_survive_a_rerun_and_can_be_restored(engine: Engine, library: Library) -> None:
    library.add("bare.flac")
    audit(engine, library)
    first = findings(engine, "missing_date")[0]
    with engine.begin() as conn:
        repo.dismiss(conn, first["fingerprint"])
    run_audit(engine)
    with engine.connect() as conn:
        open_ = {(c, s): n for c, s, n in repo.counts(conn)}
        assert ("missing_date", "info") not in open_ and repo.dismissed_count(conn) == 1
        assert [
            r.id
            for r in repo.list_page(
                conn, check="missing_date", severity=None, dismissed=True, after_id=0, limit=10
            )
        ]
    with engine.begin() as conn:
        repo.restore(conn, first["fingerprint"])
    with engine.connect() as conn:
        assert ("missing_date", "info") in {(c, s) for c, s, _ in repo.counts(conn)}


def test_audit_follows_moved_files_via_stable_track_ids(engine: Engine, library: Library) -> None:
    p = library.add("a/bare.flac")
    audit(engine, library)
    before = [f["fingerprint"] for f in findings(engine)]
    p.rename(library.root / "a/renamed.flac")
    audit(engine, library)
    assert [f["fingerprint"] for f in findings(engine)] == before


def test_progress_and_counts(engine: Engine, library: Library) -> None:
    for i in range(3):
        library.add(f"{i}.flac")
    scan(engine, [library.root])
    seen: list[tuple[int, int]] = []
    result = run_audit(engine, on_progress=lambda d, t: seen.append((d, t)))
    assert result.tracks == 3 and result.by_check["missing_title"] == 1 and seen[-1] == (3, 3)
    assert len(findings(engine, "missing_title")[0]["track_ids"]) == 3  # one finding per album
    assert result.findings == sum(result.by_check.values())


def test_bulk_stage_all_fixable_findings_of_a_check(engine: Engine, library: Library) -> None:
    from overture.audit.fixes import NoFixError, stage_fixes

    for i in range(3):
        p = library.add(f"{i}.flac", title=f"T{i}", artists=["a"], album="l", track_number=i + 1)
        pad(p, title=f"T  {i}")
    audit(engine, library)
    with engine.connect() as conn:
        rows = repo.fixable_for_check(conn, "whitespace", None, 100)
    assert len(rows) == 1  # the three tracks share an album, so one finding
    cs_id = stage_fixes(engine, rows, [library.root], label="all")
    assert cs.summary(engine, cs_id).counts == {"pending": 3}
    with engine.connect() as conn:
        none = repo.fixable_for_check(conn, "missing_title", None, 10)
    with pytest.raises(NoFixError):
        stage_fixes(engine, none, [library.root], label="x")


def test_track_ids_in_findings_match_the_index(engine: Engine, library: Library) -> None:
    library.add("bare.flac")
    audit(engine, library)
    with engine.connect() as conn:
        ids = {i for (i,) in conn.execute(select(Track.id))}
    assert all(set(f["track_ids"]) <= ids for f in findings(engine))


def test_cover_checks(engine: Engine, library: Library) -> None:
    common = {"artists": ["B"], "album_artists": ["B"], "date": "2000", "genres": ["g"]}
    paths = album(library, "Mixed", 4, **common)
    with_cover(paths[:2], "red")
    with_cover(paths[2:3], "blue")  # a different image; the fourth has none
    audit(engine, library)
    (mismatch,) = findings(engine, "cover_mismatch")
    assert "1 with none" in mismatch["message"]
    assert len(mismatch["track_ids"]) == 4
    assert len(findings(engine, "missing_cover")) == 1


def test_genre_spelling_uses_the_majority_spelling(engine: Engine, library: Library) -> None:
    for i in range(3):
        library.add(f"g/{i}.flac", title=f"t{i}", artists=["A"], album="L", genres=["Hip-Hop"])
    odd = library.add("g/9.flac", title="t9", artists=["A"], album="L", genres=["Hip Hop", "Rock"])
    audit(engine, library)
    (finding,) = findings(engine, "genre_spelling")
    assert finding["message"].startswith("Genre spelled 2 ways")
    cs.apply(engine, _stage(engine, library, finding["id"]))
    assert read_tags(odd).genres == ["Hip-Hop", "Rock"]


def test_compilation_flag_detects_many_artist_albums_and_fixes_them(
    engine: Engine, library: Library
) -> None:
    paths = [
        library.add(
            f"V/{i}.flac",
            title=f"t{i}",
            artists=[f"Artist {i}"],
            album="Now 99",
            track_number=i + 1,
            date="2000",
            genres=["Pop"],
        )
        for i in range(5)
    ]
    solo = album(
        library, "Solo", 5, artists=["One"], album_artists=["One"], date="2001", genres=["x"]
    )
    audit(engine, library)
    (finding,) = findings(engine, "compilation_flag")
    assert "5 different artists" in finding["message"] and len(finding["track_ids"]) == 5
    cs.apply(engine, _stage(engine, library, finding["id"]))
    assert all(
        read_tags(p).compilation and read_tags(p).album_artists == ["Various Artists"]
        for p in paths
    )
    run_audit(engine)
    assert findings(engine, "compilation_flag") == []
    del solo


def test_missing_cover_fix_embeds_the_folder_image_and_skips_folders_without_one(
    engine: Engine, library: Library
) -> None:
    import io

    from PIL import Image

    from overture.audit.fixes import stage_fixes

    with_art = [
        library.add(f"A/{i}.flac", title=f"t{i}", artists=["X"], album="A") for i in range(3)
    ]
    bare = library.add("B/1.flac", title="b", artists=["Y"], album="B")
    out = io.BytesIO()
    Image.new("RGB", (1800, 1200), "green").save(out, "PNG")
    (library.root / "A" / "Cover.PNG").write_bytes(
        out.getvalue()
    )  # name and extension case ignored
    audit(engine, library)
    with engine.connect() as conn:
        rows = repo.fixable_for_check(conn, "missing_cover", None, 100)
    assert len(rows) == 2  # one finding per album
    cs_id = stage_fixes(engine, rows, [library.root], label="covers")
    assert cs.summary(engine, cs_id).counts == {
        "pending": 3
    }  # the folder without an image is skipped
    cs.apply(engine, cs_id)
    covers = {read_tags(p).cover for p in with_art}
    assert len(covers) == 1 and None not in covers and read_tags(bare).cover is None
    from overture.artwork.store import get_store, inspect

    info = inspect(get_store().get(covers.pop()) or b"")
    assert (info.mime, info.width) == ("image/jpeg", 1000)  # shrunk and converted


def test_cover_mismatch_fix_copies_the_majority_cover(engine: Engine, library: Library) -> None:
    from overture.audit.fixes import stage_fixes

    paths = album(
        library, "Mixed", 4, artists=["B"], album_artists=["B"], date="2000", genres=["g"]
    )
    red = with_cover(paths[:2], "red")
    with_cover(paths[2:3], "blue")  # minority; the fourth has none
    audit(engine, library)
    (finding,) = findings(engine, "cover_mismatch")
    assert len(finding["fix"]) == 2
    with engine.connect() as conn:
        row = repo.get(conn, finding["id"])
    cs.apply(engine, stage_fixes(engine, [row], [library.root], label="covers"))
    assert {read_tags(p).cover for p in paths} == {red}

    tied = album(library, "Tied", 2, artists=["B"], album_artists=["B"], date="2000", genres=["g"])
    with_cover(tied[:1], "red")
    with_cover(tied[1:], "blue")
    run_audit(engine)  # no scan needed: the tied album is not indexed, so rescan first
    scan(engine, [library.root])
    run_audit(engine)
    tied_finding = [f for f in findings(engine, "cover_mismatch") if "Tied" in f["message"]][0]
    assert tied_finding["fix"] is None  # no clear majority, no guess


def test_findings_are_grouped_per_album_and_a_missing_image_is_explained(
    engine: Engine, library: Library
) -> None:
    from overture.audit.fixes import NoFixError, stage_fixes

    for i in range(3):
        library.add(f"A/{i}.flac", title=f"t{i}", artists=["X"], album="A")
    library.add("B/1.flac", title="b", artists=["Y"], album="B")
    audit(engine, library)
    found = findings(engine, "missing_cover")
    assert sorted(len(f["track_ids"]) for f in found) == [1, 3]
    assert len({f["fingerprint"] for f in found}) == 2

    with engine.connect() as conn:
        rows = repo.fixable_for_check(conn, "missing_cover", None, 100)
    with pytest.raises(NoFixError, match="no cover image to embed"):
        stage_fixes(engine, rows, [library.root], label="covers")

    # a lone image with an unusual name is taken as the cover
    from PIL import Image

    Image.new("RGB", (50, 50), "red").save(library.root / "A" / "scan0001.jpg")
    assert stage_fixes(engine, rows, [library.root], label="covers")
