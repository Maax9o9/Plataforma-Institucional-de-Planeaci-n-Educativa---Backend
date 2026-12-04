"""La unidad de medida de la actividad del POA del area se escribe en vez de elegirse."""

from pathlib import Path

from alembic import op

from app.shared.infrastructure.db.downgrade_guard import rechazar_si_hay_valores
from app.shared.infrastructure.db.sql_loader import execute_sql_file

revision = "0045_unidad_de_medida_libre"
down_revision = "0044_monto_de_la_actividad"
branch_labels = None
depends_on = None

SQL_FILE = (
    Path(__file__).resolve().parents[2] / "bd" / "migrations" / "0045_unidad_de_medida_libre.sql"
)


def upgrade() -> None:
    execute_sql_file(op, SQL_FILE)


def downgrade() -> None:
    # Un texto libre no tiene a que unidad del catalogo volver: «Minutas» puede
    # no existir en `unidades_medida`. Bajar la migracion con unidades escritas
    # las perderia, asi que se niega.
    conexion = op.get_bind()
    rechazar_si_hay_valores(conexion, "poa_inst_actividades", "unidad_medida")
    op.execute("ALTER TABLE poa_inst_actividades ADD COLUMN IF NOT EXISTS unidad_medida_id INTEGER")
    op.execute(
        "ALTER TABLE poa_inst_actividades "
        "ADD CONSTRAINT fk_poa_inst_actividad_unidad_medida "
        "FOREIGN KEY (unidad_medida_id) REFERENCES unidades_medida(id) ON DELETE RESTRICT"
    )
    op.drop_constraint(
        "ck_poa_inst_actividad_unidad_medida_no_vacia",
        "poa_inst_actividades",
        type_="check",
    )
    op.drop_column("poa_inst_actividades", "unidad_medida")
