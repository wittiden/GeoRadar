"""Синхронизация названий/категорий стартового справочника параметров

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

PARAMETERS = [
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
    for code, name, unit, category in PARAMETERS:
        op.execute(
            sa.text(
                "UPDATE parameters SET name = :name, unit = :unit, category = :category WHERE code = :code"
            ).bindparams(name=name, unit=unit, category=category, code=code)
        )


def downgrade() -> None:
    # Категории — метаданные; откат не восстанавливает прежние значения.
    pass
