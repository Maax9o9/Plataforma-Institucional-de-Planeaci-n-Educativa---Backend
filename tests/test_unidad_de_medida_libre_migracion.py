from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.shared.infrastructure.db.constraints import viola_la_restriccion

RAIZ = Path(__file__).resolve().parents[1]
REVISION = "0045_unidad_de_medida_libre"


@pytest.fixture
def url() -> str:
    valor = os.getenv("TEST_DATABASE_URL")
    if not valor:
        pytest.skip("TEST_DATABASE_URL no configurada")
    return valor


@pytest.fixture
async def conexion(url):
    motor = create_async_engine(url)
    try:
        async with motor.connect() as abierta:
            transaccion = await abierta.begin()
            try:
                yield abierta
            finally:
                await transaccion.rollback()
    finally:
        await motor.dispose()


async def _insertar(conexion: AsyncConnection, tabla: str, **valores) -> int:
    columnas = ", ".join(valores)
    marcadores = ", ".join(f":{columna}" for columna in valores)
    return (
        await conexion.execute(
            text(f"INSERT INTO {tabla} ({columnas}) VALUES ({marcadores}) RETURNING id"),
            valores,
        )
    ).scalar_one()


async def _un_poa_del_area(conexion: AsyncConnection) -> int:
    anio = (
        await conexion.execute(text("SELECT COALESCE(MAX(anio), 1999) + 1 FROM poa_ejercicios"))
    ).scalar_one()
    catalogo = await _insertar(
        conexion, "poa_catalogos", nombre=f"POA de prueba {uuid4().hex[:8]}", anio=anio
    )
    ejercicio = await _insertar(conexion, "poa_ejercicios", anio=anio, catalogo_id=catalogo)
    area = await _insertar(conexion, "areas", nombre=f"Área de prueba {uuid4().hex[:8]}")
    return await _insertar(conexion, "poa_inst_areas", ejercicio_id=ejercicio, area_id=area)


async def _actividad(conexion: AsyncConnection, **valores) -> int:
    return await _insertar(
        conexion,
        "poa_inst_actividades",
        **{
            "poa_area_id": await _un_poa_del_area(conexion),
            "denominacion": "Realizar reuniones de seguimiento",
            **valores,
        },
    )


async def _programar(conexion: AsyncConnection, actividad: int, metas: dict[int, str]) -> None:
    for mes in range(1, 13):
        await conexion.execute(
            text(
                "INSERT INTO poa_inst_programacion_mensual (actividad_id, mes, meta, incluido) "
                "VALUES (:actividad, :mes, :meta, :incluido)"
            ),
            {
                "actividad": actividad,
                "mes": mes,
                "meta": metas.get(mes, "0"),
                "incluido": mes in metas,
            },
        )


async def _la_unidad(conexion: AsyncConnection, actividad: int) -> str | None:
    return (
        await conexion.execute(
            text("SELECT unidad_medida FROM poa_inst_actividades WHERE id = :id"),
            {"id": actividad},
        )
    ).scalar_one()


async def _columna(conexion: AsyncConnection, columna: str) -> tuple | None:
    return (
        await conexion.execute(
            text(
                "SELECT format_type(a.atttypid, a.atttypmod), NOT a.attnotnull "
                "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                "WHERE c.relnamespace = 'public'::regnamespace "
                "AND c.relname = 'poa_inst_actividades' "
                "AND a.attname = :columna AND NOT a.attisdropped"
            ),
            {"columna": columna},
        )
    ).one_or_none()


async def _correr(conexion: AsyncConnection, paso: str) -> None:
    modulo = (
        ScriptDirectory.from_config(Config(str(RAIZ / "alembic.ini"))).get_revision(REVISION).module
    )

    def dentro(sincrona) -> None:
        with Operations.context(MigrationContext.configure(sincrona)):
            getattr(modulo, paso)()

    await conexion.run_sync(dentro)


async def _bajar_o_saltar(conexion: AsyncConnection) -> None:
    escritas = (
        await conexion.execute(text("SELECT count(unidad_medida) FROM poa_inst_actividades"))
    ).scalar_one()
    if escritas:
        pytest.skip("La base ya trae unidades escritas: la 0045 no se puede bajar aquí.")
    await _correr(conexion, "downgrade")


async def _unidad_del_catalogo(conexion: AsyncConnection) -> int:
    return await _insertar(
        conexion,
        "unidades_medida",
        clave=f"prueba-{uuid4().hex[:20]}",
        nombre="Minuta",
        plural="Minutas",
    )


async def test_la_unidad_es_un_texto_de_hasta_cien_caracteres_que_admite_nulo(conexion):
    assert await _columna(conexion, "unidad_medida") == ("character varying(100)", True)


async def test_la_actividad_ya_no_apunta_al_catalogo(conexion):
    assert await _columna(conexion, "unidad_medida_id") is None


async def test_la_unidad_escrita_se_guarda_tal_cual(conexion):
    actividad = await _actividad(conexion, unidad_medida="Minutas de seguimiento")

    assert await _la_unidad(conexion, actividad) == "Minutas de seguimiento"


@pytest.mark.parametrize("en_blanco", ["", "   "])
async def test_una_unidad_en_blanco_no_entra(conexion, en_blanco):
    with pytest.raises(DBAPIError) as caido:
        async with conexion.begin_nested():
            await _actividad(conexion, unidad_medida=en_blanco)

    assert viola_la_restriccion(caido.value, "ck_poa_inst_actividad_unidad_medida_no_vacia")


async def test_bajar_la_migracion_con_unidades_escritas_se_rechaza(conexion):
    await _actividad(conexion, unidad_medida="Actas")

    with pytest.raises(RuntimeError):
        async with conexion.begin_nested():
            await _correr(conexion, "downgrade")


@pytest.mark.parametrize(
    ("metas", "esperada"),
    [({3: "1"}, "Minuta"), ({3: "1", 4: "1"}, "Minutas"), ({}, "Minutas")],
)
async def test_lo_ya_capturado_se_queda_con_lo_que_se_imprimia(conexion, metas, esperada):
    await _bajar_o_saltar(conexion)
    actividad = await _actividad(conexion, unidad_medida_id=await _unidad_del_catalogo(conexion))
    await _programar(conexion, actividad, metas)

    await _correr(conexion, "upgrade")

    assert await _la_unidad(conexion, actividad) == esperada


async def test_una_actividad_sin_unidad_sigue_sin_unidad(conexion):
    await _bajar_o_saltar(conexion)
    actividad = await _actividad(conexion)

    await _correr(conexion, "upgrade")

    assert await _la_unidad(conexion, actividad) is None
