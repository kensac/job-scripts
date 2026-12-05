"""Derived posting answers, skill rows, and classified places."""

from __future__ import annotations

import datetime
from typing import Any

from pgvector.sqlalchemy import HALFVEC, Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now


class JobRequirements(Base):
    """What a posting says it requires, keyed by url rather than by job id.

    No foreign key to jobs, deliberately: a quarter of the urls with stored page
    text have no job row, and those postings are closed and unscrapable. Same
    reasoning as ai_queries - a cache of paid AI work outlives the job row.
    """

    __tablename__ = "job_requirements"
    __table_args__ = (
        Index("idx_job_requirements_seniority", "seniority"),
        Index("idx_job_requirements_employment", "employment_type"),
    )

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    has_requirements: Mapped[bool] = mapped_column(Boolean)
    # NULL is "the posting does not say", which is not "zero" and not "none".
    yoe_min: Mapped[int | None]
    yoe_max: Mapped[int | None]
    degree_min: Mapped[str | None] = mapped_column(Text)
    degree_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    degree_fields: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    enrollment_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    seniority: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(Text)
    clearance: Mapped[str | None] = mapped_column(Text)
    citizenship_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    sponsorship: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(Text)
    # The page fetch the answer was read from (a page_texts id). Ids are not
    # TOASTed, so "is there a newer page for this url" is an index read rather
    # than a detoast of the corpus; the hash above then decides whether the
    # text actually changed and the work needs paying for again.
    content_row_id: Mapped[int | None] = mapped_column(BigInteger)
    extracted_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class JobComp(Base):
    """The pay a posting's page states, read by the comp derivation
    (tasks.derivations.compensation). A row means the page was read; NULL amounts mean it states
    none. Keyed by url with no foreign key, like the other derived tables: a
    cache of paid work outlives the job row.

    Amounts are yearly (core.derivations.compensation.PERIOD_TO_YEARLY); `comp_period`,
    `comp_currency` and `comp_basis` say what was advertised, so the figure can
    be re-derived and audited.
    """

    __tablename__ = "job_comp"

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    comp_min: Mapped[int | None] = mapped_column(BigInteger)
    comp_max: Mapped[int | None] = mapped_column(BigInteger)
    comp_text: Mapped[str | None] = mapped_column(Text)
    comp_period: Mapped[str | None] = mapped_column(Text)
    comp_currency: Mapped[str | None] = mapped_column(Text)
    comp_basis: Mapped[str | None] = mapped_column(Text)
    # NULL on answers copied from jobs, which never recorded them.
    model: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(Text)
    # The page fetch the answer was read from. NULL on 62,004 answers from
    # before fetches were recorded (2026-10-10); those are never re-read.
    content_row_id: Mapped[int | None] = mapped_column(BigInteger)
    extracted_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class JobEmbedding(Base):
    """The vectors the removed paid sweep bought (text-embedding-3-small,
    1,536 wide). Nothing reads or writes it; it is dropped once no image on
    the fleet names it."""

    __tablename__ = "job_embeddings"

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[Any] = mapped_column(Vector(1536))
    model: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(Text)
    content_row_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class PostingEmbedding(Base):
    """One vector per posting from the instance's embedding model
    (core.derivations.embeddings), stored under that model's name.

    halfvec of any width: the width is the model's (embedding_models), and
    every reader compares only vectors of the configured model, so two widths
    never meet. Two bytes a dimension instead of four: cosine ranking of
    normalised vectors does not move at that precision. No vector index: the
    similarity queries are scoped to one person's visible slice or ranking,
    an exact scan.
    """

    __tablename__ = "posting_embeddings"

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[Any] = mapped_column(HALFVEC())
    model: Mapped[str] = mapped_column(Text)
    # sha256 of the text embedded (after its company's shared text was taken
    # out), so a re-scrape or a rebuilt profile that leaves it unchanged is
    # re-stamped, not embedded again (tasks.derivations.posting_embeddings).
    content_hash: Mapped[str | None] = mapped_column(Text)
    content_row_id: Mapped[int | None] = mapped_column(BigInteger)
    # The company profile the text was stripped under; a newer profile makes
    # the row a candidate again. NULL when the company had none.
    profiled_at: Mapped[datetime.datetime | None] = mapped_column()
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class EmbeddingModel(Base):
    """A model postings have been embedded with: the width of its vectors
    and the document prefix its texts were embedded with, both recorded from
    its first vectors. A model that later answers another width, or is
    configured with another prefix under the same name, is refused
    (tasks.derivations.posting_embeddings.storage.register)."""

    __tablename__ = "embedding_models"
    __table_args__ = (CheckConstraint("dimensions > 0", name="ck_embedding_models_dimensions"),)

    model: Mapped[str] = mapped_column(Text, primary_key=True)
    dimensions: Mapped[int] = mapped_column(Integer)
    document_prefix: Mapped[str] = mapped_column(Text)
    first_embedded_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class JobProfile(Base):
    """Versioned shadow classification of one exact content observation.

    Nothing reads or writes it: the classifier is removed. The table stays
    for one release so an image still on the fleet that names it keeps
    working; the next release drops it."""

    __tablename__ = "job_profiles"
    __table_args__ = (
        UniqueConstraint(
            "content_row_id", "classifier_version", "model", name="uq_job_profiles_derivation"
        ),
        CheckConstraint("cardinality(role_tracks) <= 2", name="ck_job_profiles_two_tracks"),
        Index("idx_job_profiles_url_classified", "url", text("classified_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    # The page fetch the profile was read from. For 3,502 of 84,052 profiles
    # (2026-10-10) that is a 'verification' fetch: text older verification
    # kept on its answer, moved into page_fetches under the answer's id. No
    # foreign key, like content_row_id on job_requirements and job_embeddings;
    # a profile whose row is not a url's newest fetch reads as superseded.
    content_row_id: Mapped[int] = mapped_column(BigInteger)
    content_hash: Mapped[str] = mapped_column(Text)
    classifier_version: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    primary_role_family: Mapped[str] = mapped_column(Text)
    role_tracks: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    career_stage: Mapped[str] = mapped_column(Text)
    employment_type: Mapped[str] = mapped_column(Text)
    organization_sector: Mapped[str] = mapped_column(Text)
    people_manager: Mapped[bool | None] = mapped_column(Boolean)
    company_selectivity: Mapped[str] = mapped_column(Text)
    role_selectivity: Mapped[str] = mapped_column(Text)
    classified_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class JobSkill(Base):
    """One row per skill a posting names, canonical form beside the raw text.

    Rows rather than an array column because the whole feature is a GROUP BY
    over a filtered slice. skill_raw is the primary key component so two raw
    spellings may collapse onto one canonical skill without colliding, and so a
    better normalisation is an UPDATE rather than another paid AI pass.
    """

    __tablename__ = "job_skills"
    __table_args__ = (Index("idx_job_skills_skill", "skill", "kind"),)

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    skill_raw: Mapped[str] = mapped_column(Text, primary_key=True)
    skill: Mapped[str] = mapped_column(Text)


class Location(Base):
    """One row per distinct location string a board has written, classified
    once into a place, so exclusions match places rather than text.

    71,574 location values on active postings collapse to 8,735 distinct
    strings (2026-09-04), so nearly every posting's location is a lookup here
    and only a never-seen string costs a model call. A word match on the raw
    text cannot know that "London" is the UK or "Bengaluru" is India; this
    can. Rows are data: a wrong classification is fixed by PUT
    /admin/locations/{text}, not a deploy. country is ISO 3166-1 alpha-2,
    region the US state or Canadian province code, city in English; all NULL
    when the string names no single place ("Multiple locations", "US or
    Canada"), which excludes nothing.
    """

    __tablename__ = "locations"
    __table_args__ = (
        # A criterion's place against every location's places, by JSON
        # containment (api.board.criteria). Read through this, the match set
        # for "United States" took 254 ms; comparing every location's places
        # element by element, 664 ms, and the UK and Canada exclusion 2 ms
        # against 1,285 ms (production copy, 2026-11-26).
        Index(
            "idx_locations_places",
            "places",
            postgresql_using="gin",
            postgresql_ops={"places": "jsonb_path_ops"},
        ),
    )

    # The column is named text; the attribute is not, because a class attribute
    # called text would shadow sqlalchemy.text for the columns after it.
    string: Mapped[str] = mapped_column("text", Text, primary_key=True)
    country: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    remote: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Every place the string names, [{country, region, city}], in the order
    # written. "London, Montreal, Singapore" is three; the columns above are
    # the first, for display. A criterion matches when any of them does.
    places: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    model: Mapped[str | None] = mapped_column(Text)
    classified_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class CompanyTextProfile(Base):
    """When a company's shared paragraphs were last read, and from how many of
    its distinct titles (core.derivations.company_text). Derived: rebuilt by
    tasks.derivations.posting_embeddings whenever the company has more titles
    than its profile counted, or when it was built under an older rule."""

    __tablename__ = "company_text_profiles"

    company_key: Mapped[str] = mapped_column(Text, primary_key=True)
    titles: Mapped[int] = mapped_column(Integer)
    profiled_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # core.derivations.company_text.PROFILE_RULE when it was built; an older
    # rule's profile is rebuilt.
    rule: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class CompanySharedParagraph(Base):
    """One paragraph a company repeats across roles, by the SHA-256 of its
    words (core.derivations.company_text.paragraph_key). Derived with its
    company's profile, replaced whole when the profile is rebuilt."""

    __tablename__ = "company_shared_paragraphs"

    company_key: Mapped[str] = mapped_column(Text, primary_key=True)
    paragraph_sha: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)


class RankingModel(Base):
    """A model fitted on posting embeddings (posting_embeddings): its weights
    and intercept, so a posting's score is one inner product in SQL, the
    examples it was fitted on, and how it scored on examples it did not see.
    The latest row of a kind (and person) is the one in use. `tech_scope`
    decides the scope of a posting whose title names technical work only
    vaguely (core.tech_scope); `taste` ranks postings for one person
    (core.taste)."""

    __tablename__ = "ranking_models"
    __table_args__ = (
        CheckConstraint("kind IN ('tech_scope', 'taste')", name="ck_ranking_models_kind"),
        Index("idx_ranking_models_latest", "kind", "user_id", text("id DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE")
    )
    # The posting_embeddings model the weights apply to, and are as wide as.
    embedding_model: Mapped[str] = mapped_column(Text)
    weights: Mapped[Any] = mapped_column(HALFVEC())
    intercept: Mapped[float] = mapped_column(Float)
    examples: Mapped[dict[str, Any]] = mapped_column(JSONB)
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSONB)
    trained_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class PostingScope(Base):
    """Whether an embedded posting is tech work, and what decided: its title,
    or its text through the latest tech_scope model (core.tech_scope)."""

    __tablename__ = "posting_scopes"
    __table_args__ = (
        CheckConstraint("decided_by IN ('title', 'text')", name="ck_posting_scopes_decided_by"),
    )

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    in_scope: Mapped[bool] = mapped_column(Boolean)
    decided_by: Mapped[str] = mapped_column(Text)
    model_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ranking_models.id", ondelete="SET NULL")
    )
    scored_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class RecommendationRun(Base):
    """A person's latest For you ranking (api.for_you): the model it ranked
    with, how many postings it holds, and when."""

    __tablename__ = "recommendation_runs"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    run_id: Mapped[int] = mapped_column(BigInteger)
    model_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ranking_models.id", ondelete="CASCADE")
    )
    postings: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class RecommendedPosting(Base):
    """One posting of a person's latest For you ranking (api.for_you): its
    taste score and rank, whether every enabled filter kept it, and the row
    it is folded into when a listing of the same job ranks above it
    (api.for_you._fold)."""

    __tablename__ = "recommended_postings"
    __table_args__ = (
        Index(
            "idx_recommended_postings_rows",
            "user_id",
            "rank",
            postgresql_where=text("copy_of IS NULL"),
        ),
        Index("idx_recommended_postings_copies", "user_id", "copy_of"),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    score: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)
    kept: Mapped[bool] = mapped_column(Boolean)
    copy_of: Mapped[int | None] = mapped_column(BigInteger)
