from __future__ import annotations

import os
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.scripts.sembrar_entorno import sembrar

CONTRASENA = "siembra-de-pruebas-2026"
ANIO = 2098


@pytest.fixture
def ajustes() -> Settings:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL no configurada")
    return Settings(environment="development", database_url=url, secret_key="x" * 48)


@pytest.fixture
async def base_vacia(ajustes):
    motor = create_async_engine(ajustes.database_url)
    async with motor.begin() as conexion:
        await conexion.execute(text("DELETE FROM poa_inst_aperturas"))
        await conexion.execute(text("DELETE FROM poa_inst_actividades"))
        await conexion.execute(text("DELETE FROM poa_inst_areas"))
        await conexion.execute(
            text("DELETE FROM poa_ejercicios WHERE anio = :anio"), {"anio": ANIO}
        )
    yield motor
    await motor.dispose()


async def _una(motor, sql: str, **parametros):
    async with motor.connect() as conexion:
        return (await conexion.execute(text(sql), parametros)).scalar_one()


async def test_la_siembra_deja_las_areas_la_cuenta_el_ejercicio_y_el_poa_abierto(
    ajustes, base_vacia
):
    resumen = await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    assert resumen["areas"] == 28
    assert resumen["poa_abiertos"] >= 28
    assert await _una(base_vacia, "SELECT COUNT(*) FROM areas WHERE activo") >= 28
    assert await _una(
        base_vacia,
        "SELECT COUNT(*) FROM usuarios WHERE correo = :correo",
        correo="siembra@upchiapas.edu.mx",
    ) == 1
    assert await _una(
        base_vacia, "SELECT COUNT(*) FROM poa_ejercicios WHERE anio = :anio", anio=ANIO
    ) == 1


async def test_el_poa_de_cada_area_queda_con_su_periodo_abierto(ajustes, base_vacia):
    await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    sin_apertura = await _una(
        base_vacia,
        """
        SELECT COUNT(*) FROM poa_inst_areas pa
        WHERE pa.ejercicio_id = (SELECT id FROM poa_ejercicios WHERE anio = :anio)
          AND NOT EXISTS (SELECT 1 FROM poa_inst_aperturas ap WHERE ap.poa_area_id = pa.id)
        """,
        anio=ANIO,
    )
    assert sin_apertura == 0
    assert await _una(
        base_vacia,
        """
        SELECT COUNT(*) FROM poa_inst_aperturas ap
        JOIN poa_inst_areas pa ON pa.id = ap.poa_area_id
        WHERE pa.ejercicio_id = (SELECT id FROM poa_ejercicios WHERE anio = :anio)
          AND ap.desde = :desde AND ap.hasta = :hasta
        """,
        anio=ANIO,
        desde=date(ANIO, 1, 1),
        hasta=date(ANIO, 12, 31),
    ) >= 28


async def test_el_pide_queda_cargado_y_publicado(ajustes, base_vacia):
    resumen = await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    assert await _una(
        base_vacia,
        "SELECT COUNT(*) FROM nodos_estrategicos WHERE version_id = :version",
        version=resumen["version_del_pide"],
    ) > 0
    assert await _una(
        base_vacia,
        "SELECT publicada_en IS NOT NULL FROM instrumento_versiones WHERE id = :version",
        version=resumen["version_del_pide"],
    ) is True


async def test_sembrar_dos_veces_no_duplica_nada(ajustes, base_vacia):
    primera = await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    segunda = await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    assert segunda["ejercicio_id"] == primera["ejercicio_id"]
    assert segunda["version_del_pide"] == primera["version_del_pide"]
    assert segunda["nodos_del_pide"] == 0
    assert await _una(
        base_vacia,
        """
        SELECT COUNT(*) FROM poa_inst_aperturas ap
        JOIN poa_inst_areas pa ON pa.id = ap.poa_area_id
        WHERE pa.ejercicio_id = :ejercicio
        """,
        ejercicio=primera["ejercicio_id"],
    ) == primera["poa_abiertos"]


async def test_la_cuenta_sembrada_entra_y_es_de_planeacion(ajustes, base_vacia):
    await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

    from app.core.security import verify_password

    async with base_vacia.connect() as conexion:
        guardado = (
            await conexion.execute(
                text(
                    "SELECT u.hash_password, "
                    "(SELECT COUNT(*) FROM usuario_roles r "
                    " WHERE r.usuario_id = u.id AND r.rol = 'planeacion') "
                    "FROM usuarios u WHERE u.correo = :correo"
                ),
                {"correo": "siembra@upchiapas.edu.mx"},
            )
        ).one()

    assert verify_password(CONTRASENA, guardado[0]) is True
    assert guardado[1] == 1


async def test_un_area_renombrada_o_desactivada_en_la_plataforma_se_respeta(
    ajustes, base_vacia
):
    await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)
    async with base_vacia.begin() as conexion:
        original = (
            await conexion.execute(
                text("SELECT nombre FROM areas WHERE codigo = 'DIR-002'")
            )
        ).scalar_one()
        await conexion.execute(
            text(
                "UPDATE areas SET nombre = 'Unidad Jurídica', activo = FALSE "
                "WHERE codigo = 'DIR-002'"
            )
        )
    try:
        await sembrar(ajustes, ANIO, "siembra@upchiapas.edu.mx", CONTRASENA)

        assert await _una(
            base_vacia, "SELECT nombre FROM areas WHERE codigo = 'DIR-002'"
        ) == "Unidad Jurídica"
        assert await _una(
            base_vacia, "SELECT activo FROM areas WHERE codigo = 'DIR-002'"
        ) is False
        assert await _una(
            base_vacia, "SELECT COUNT(*) FROM areas WHERE nombre = :nombre", nombre=original
        ) == 0
    finally:
        async with base_vacia.begin() as conexion:
            await conexion.execute(
                text("UPDATE areas SET nombre = :nombre, activo = TRUE WHERE codigo = 'DIR-002'"),
                {"nombre": original},
            )
