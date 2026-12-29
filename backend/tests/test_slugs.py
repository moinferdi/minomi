"""Unit tests for slugify and unique slug generation."""
from sqlalchemy.orm import Session

from app.models import Collection, CollectionEntry
from app.services.slugs import slugify, slug_in_use, unique_slug


def _collection(db: Session, key: str = "courses") -> Collection:
    collection = Collection(key=key, name="Kurse", fields=[])
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return collection


def test_slugify_transliterates_german_characters() -> None:
    assert slugify("Über die Brücke") == "ueber-die-bruecke"
    assert slugify("ÄÖÜ ß") == "aeoeue-ss"
    assert slugify("Straße") == "strasse"


def test_slugify_strips_diacritics_and_punctuation() -> None:
    assert slugify("Café Crème!") == "cafe-creme"
    assert slugify("  Hello   World  ") == "hello-world"
    assert slugify("a/b & c") == "a-b-c"
    assert slugify("---") == ""
    assert slugify("") == ""


def test_unique_slug_appends_suffix(db: Session) -> None:
    collection = _collection(db)
    db.add(CollectionEntry(collection_id=collection.id, data={}, slug="kurs"))
    db.add(CollectionEntry(collection_id=collection.id, data={}, slug="kurs-2"))
    db.commit()

    assert slug_in_use(db, collection.id, "kurs") is True
    assert slug_in_use(db, collection.id, "frei") is False
    assert unique_slug(db, collection.id, "Kurs") == "kurs-3"
    assert unique_slug(db, collection.id, "Neuer Kurs") == "neuer-kurs"


def test_unique_slug_falls_back_for_empty_base(db: Session) -> None:
    collection = _collection(db)
    assert unique_slug(db, collection.id, "!!!") == "eintrag"


def test_unique_slug_excludes_entry_and_other_collections(db: Session) -> None:
    collection = _collection(db, "courses")
    other = _collection(db, "locations")
    entry = CollectionEntry(collection_id=collection.id, data={}, slug="kurs")
    db.add(entry)
    db.add(CollectionEntry(collection_id=other.id, data={}, slug="kurs"))
    db.commit()
    db.refresh(entry)

    # Same slug in another collection does not count.
    assert slug_in_use(db, collection.id, "kurs") is True
    # Excluding the entry itself frees the slug.
    assert slug_in_use(db, collection.id, "kurs", exclude_entry_id=entry.id) is False
    assert (
        unique_slug(db, collection.id, "kurs", exclude_entry_id=entry.id) == "kurs"
    )


def test_unique_slug_respects_length_limit(db: Session) -> None:
    collection = _collection(db)
    long_base = "a" * 300
    slug = unique_slug(db, collection.id, long_base)
    assert len(slug) <= 240
