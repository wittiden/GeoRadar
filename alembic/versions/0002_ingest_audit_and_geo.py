"""uploads, collection_runs, source_snapshots, unit/qualifier, индексы, справочник

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PARAMETERS = [
    # code, name, unit, category
    ("gamma_dose_rate", "Мощность дозы гамма-излучения", "uSv/h", "radiation"),
    ("air_so2_pdk", "Серы диоксид, воздух, доли ПДК", "pdk_ratio", "air"),
    ("air_co_pdk", "Углерод оксид, воздух, доли ПДК", "pdk_ratio", "air"),
    ("air_no2_pdk", "Азота диоксид, воздух, доли ПДК", "pdk_ratio", "air"),
    ("air_no_pdk", "Азота оксид, воздух, доли ПДК", "pdk_ratio", "air"),
    ("air_o3_pdk", "Приземный озон, воздух, доли ПДК", "pdk_ratio", "air"),
    ("air_pm10_pdk", "ТЧ-10, воздух, доли ПДК (за предыдущие сутки)", "pdk_ratio", "air"),
    ("air_pm25_pdk", "ТЧ-2,5, воздух, доли ПДК (за предыдущие сутки)", "pdk_ratio", "air"),
    ("air_o_xylene", "О-Ксилол, воздух", "ug/m3", "air"),
    ("ikav_no2", "ИКАВ по азота диоксиду", "class", "air"),
    ("ikav_co", "ИКАВ по углерод оксиду", "class", "air"),
    ("ikav_so2", "ИКАВ по серы диоксиду", "class", "air"),
    ("ikav_o3", "ИКАВ по приземному озону", "class", "air"),
    ("water_class_bio", "Класс качества воды по гидробиологическим показателям", "class", "water"),
    ("water_class_chem", "Класс качества воды по гидрохимическим показателям", "class", "water"),
    ("air_pm_total", "Твёрдые частицы (недифференцированная пыль/аэрозоль), воздух", "ug/m3", "air"),
    ("air_co", "Углерод оксид, воздух", "ug/m3", "air"),
    ("air_no2", "Азота диоксид, воздух", "ug/m3", "air"),
    ("air_so2", "Серы диоксид, воздух", "ug/m3", "air"),
    ("air_formaldehyde", "Формальдегид, воздух", "ug/m3", "air"),
    ("emis_pm_total", "Твёрдые частицы, выброс", "mg/dm3", "emission"),
    ("emis_co", "Углерод оксид, выброс", "mg/dm3", "emission"),
    ("emis_no2", "Азот (IV) оксид, выброс", "mg/dm3", "emission"),
]


def upgrade() -> None:
    # --- parameters -------------------------------------------------------
    op.add_column("parameters", sa.Column("category", sa.Text(), nullable=False, server_default="other"))
    op.add_column("parameters", sa.Column("description", sa.Text()))

    parameters = sa.table(
        "parameters",
        sa.column("code", sa.Text),
        sa.column("name", sa.Text),
        sa.column("unit", sa.Text),
        sa.column("category", sa.Text),
    )
    op.execute(
        postgresql.insert(parameters)
        .values(
            [{"code": c, "name": n, "unit": u, "category": cat} for c, n, u, cat in PARAMETERS]
        )
        .on_conflict_do_nothing(index_elements=["code"])
    )

    # --- stations ---------------------------------------------------------
    op.add_column(
        "stations", sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    )
    op.add_column(
        "stations", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    )
    op.create_index("ix_stations_source", "stations", ["source"])
    op.create_index("ix_stations_lat_lon", "stations", ["lat", "lon"])
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_index(
        "ix_stations_name_trgm",
        "stations",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )

    # --- uploads ----------------------------------------------------------
    op.create_table(
        "uploads",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("filename", sa.Text()),
        sa.Column("content_type", sa.Text()),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False, server_default="running"),
        sa.Column("rows_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_uploads_sha256", "uploads", ["sha256"])

    # --- measurements: unit, qualifier, FK, indexes -----------------------
    op.add_column("measurements", sa.Column("unit", sa.Text(), nullable=True))
    op.execute(
        "UPDATE measurements AS m SET unit = COALESCE(p.unit, '') "
        "FROM parameters AS p WHERE p.code = m.parameter"
    )
    op.alter_column("measurements", "unit", nullable=False, server_default="")
    op.add_column(
        "measurements",
        sa.Column("value_qualifier", sa.Text(), nullable=False, server_default="eq"),
    )
    op.create_foreign_key(
        "fk_measurements_upload_id", "measurements", "uploads", ["upload_id"], ["id"]
    )
    op.create_index("ix_measurements_measured_at", "measurements", ["measured_at"])
    op.create_index("ix_measurements_station_measured_at", "measurements", ["station_id", "measured_at"])
    op.create_index("ix_measurements_upload_id", "measurements", ["upload_id"])

    # --- collection_runs --------------------------------------------------
    op.create_table(
        "collection_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False, server_default="api"),
        sa.Column("status", sa.Text(), nullable=False, server_default="running"),
        sa.Column("task_id", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Double()),
        sa.Column("received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", postgresql.JSONB()),
    )
    op.create_index("ix_collection_runs_source_started", "collection_runs", ["source", "started_at"])

    # --- source_snapshots -------------------------------------------------
    op.create_table(
        "source_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("dataset", sa.Text(), nullable=False),
        sa.Column("url", sa.Text()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("item_count", sa.Integer()),
        sa.Column("payload", sa.LargeBinary()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("seen_count", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("source", "dataset", "sha256", name="uq_source_snapshots_source_dataset_sha"),
    )
    op.create_index(
        "ix_source_snapshots_source_dataset_fetched",
        "source_snapshots",
        ["source", "dataset", "fetched_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_source_snapshots_source_dataset_fetched", table_name="source_snapshots")
    op.drop_table("source_snapshots")

    op.drop_index("ix_collection_runs_source_started", table_name="collection_runs")
    op.drop_table("collection_runs")

    op.drop_index("ix_measurements_upload_id", table_name="measurements")
    op.drop_index("ix_measurements_station_measured_at", table_name="measurements")
    op.drop_index("ix_measurements_measured_at", table_name="measurements")
    op.drop_constraint("fk_measurements_upload_id", "measurements", type_="foreignkey")
    op.drop_column("measurements", "value_qualifier")
    op.drop_column("measurements", "unit")

    op.drop_index("ix_uploads_sha256", table_name="uploads")
    op.drop_table("uploads")

    op.drop_index("ix_stations_name_trgm", table_name="stations")
    op.drop_index("ix_stations_lat_lon", table_name="stations")
    op.drop_index("ix_stations_source", table_name="stations")
    op.drop_column("stations", "updated_at")
    op.drop_column("stations", "created_at")

    op.drop_column("parameters", "description")
    op.drop_column("parameters", "category")
