from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.core.config import Settings
from app.core.security import hash_password
from app.modules.institutional_catalogs.infrastructure.sql_repository import (
    SqlAlchemyInstrumentRepository,
    SqlAlchemyInstrumentVersionRepository,
)
from app.modules.institutional_catalogs.infrastructure.strategic_tree_sql_repository import (
    SqlAlchemyStrategicTreeRepository,
)
from app.scripts.cargar_pide import SEMILLA_DEL_PIDE, asegurar_version, cargar_pide
from app.shared.infrastructure.db.session import create_database

SEMILLA_DE_LAS_AREAS = (
    Path(__file__).resolve().parents[2] / "bd" / "semillas" / "areas-upchiapas.json"
)

CORREO_POR_OMISION = "planeacion@upchiapas.edu.mx"
NOMBRE_POR_OMISION = "Dirección de Planeación Educativa"
LARGO_MINIMO_DE_LA_CONTRASENA = 12

EN_PRODUCCION_NO = (
    "La siembra no corre en producción: las áreas, las cuentas y los ejercicios se dan de alta "
    "desde la plataforma."
)
SIN_CONTRASENA = (
    f"Defina SEMILLA_CONTRASENA con al menos {LARGO_MINIMO_DE_LA_CONTRASENA} caracteres."
)


async def _escalar(conexion: AsyncConnection, sql: str, **parametros) -> int:
    return (await conexion.execute(text(sql), parametros)).scalar_one()


async def sembrar_las_areas(conexion: AsyncConnection) -> int:
    """Da de alta las áreas de la semilla que todavía no existen.

    Un área que ya está, por su código o por su nombre, se deja como está: una
    vez sembradas, las áreas se administran desde la plataforma, y ahí se
    renombran o se desactivan. Si la siembra las reconociera sólo por el nombre,
    un área renombrada chocaría con su propio código y el despliegue se
    detendría antes de levantar la API.
    """
    declaradas = json.loads(SEMILLA_DE_LAS_AREAS.read_text(encoding="utf-8"))["areas"]
    for area in declaradas:
        await conexion.execute(
            text(
                """
                INSERT INTO areas (codigo, nombre, tipo, activo)
                VALUES (:codigo, :nombre, :tipo, TRUE)
                ON CONFLICT DO NOTHING
                """
            ),
            area,
        )
    return len(declaradas)


async def sembrar_la_cuenta(conexion: AsyncConnection, correo: str, contrasena: str) -> int:
    usuario_id = await _escalar(
        conexion,
        """
        INSERT INTO usuarios (
            nombre, correo, hash_password, area_id, activo,
            notificar_correo, requiere_configurar_contrasena
        )
        VALUES (
            :nombre, :correo, :hash, (SELECT id FROM areas WHERE nombre = :area),
            TRUE, TRUE, FALSE
        )
        ON CONFLICT (correo) DO UPDATE SET activo = TRUE
        RETURNING id
        """,
        nombre=NOMBRE_POR_OMISION,
        correo=correo,
        hash=hash_password(contrasena),
        area=NOMBRE_POR_OMISION,
    )
    for rol in ("planeacion", "admin_sistema"):
        await conexion.execute(
            text(
                "INSERT INTO usuario_roles (usuario_id, rol) VALUES (:usuario, CAST(:rol AS rol)) "
                "ON CONFLICT DO NOTHING"
            ),
            {"usuario": usuario_id, "rol": rol},
        )
    return usuario_id


async def sembrar_el_ejercicio(conexion: AsyncConnection, anio: int, creado_por: int) -> int:
    catalogo_id = await _escalar(
        conexion,
        """
        INSERT INTO poa_catalogos (nombre, anio, origen, creado_por)
        VALUES (:nombre, :anio, 'Siembra del entorno', :creado_por)
        ON CONFLICT (nombre) DO UPDATE SET anio = EXCLUDED.anio
        RETURNING id
        """,
        nombre=f"POA {anio}",
        anio=anio,
        creado_por=creado_por,
    )
    return await _escalar(
        conexion,
        """
        INSERT INTO poa_ejercicios (anio, catalogo_id)
        VALUES (:anio, :catalogo)
        ON CONFLICT (anio) DO UPDATE SET catalogo_id = EXCLUDED.catalogo_id
        RETURNING id
        """,
        anio=anio,
        catalogo=catalogo_id,
    )


async def abrir_el_poa_de_las_areas(
    conexion: AsyncConnection, ejercicio_id: int, desde: date, hasta: date, abierto_por: int
) -> int:
    areas = (await conexion.execute(text("SELECT id FROM areas WHERE activo"))).scalars().all()
    for area_id in areas:
        poa_area_id = await _escalar(
            conexion,
            """
            INSERT INTO poa_inst_areas (ejercicio_id, area_id, estado)
            VALUES (:ejercicio, :area, 'borrador')
            ON CONFLICT (ejercicio_id, area_id) DO UPDATE SET ejercicio_id = EXCLUDED.ejercicio_id
            RETURNING id
            """,
            ejercicio=ejercicio_id,
            area=area_id,
        )
        ya_abierto = (
            await conexion.execute(
                text("SELECT COUNT(*) FROM poa_inst_aperturas WHERE poa_area_id = :poa_area"),
                {"poa_area": poa_area_id},
            )
        ).scalar_one()
        if ya_abierto:
            continue
        await conexion.execute(
            text(
                """
                INSERT INTO poa_inst_aperturas
                    (poa_area_id, numero, desde, hasta, motivo, abierto_por)
                VALUES (:poa_area, 1, :desde, :hasta, 'Siembra del entorno', :abierto_por)
                """
            ),
            {
                "poa_area": poa_area_id,
                "desde": desde,
                "hasta": hasta,
                "abierto_por": abierto_por,
            },
        )
    return len(areas)


async def sembrar_el_pide(settings: Settings) -> tuple[int, int]:
    _, fabrica = create_database(settings)
    instrumentos = SqlAlchemyInstrumentRepository(fabrica)
    versiones = SqlAlchemyInstrumentVersionRepository(fabrica)
    arbol = SqlAlchemyStrategicTreeRepository(fabrica)
    version_id = await asegurar_version(SEMILLA_DEL_PIDE, instrumentos, versiones)
    resumen = await cargar_pide(SEMILLA_DEL_PIDE, version_id, arbol)
    async with fabrica() as sesion:
        await sesion.execute(
            text(
                "UPDATE instrumento_versiones SET publicada_en = COALESCE(publicada_en, now()) "
                "WHERE id = :version"
            ),
            {"version": version_id},
        )
        await sesion.commit()
    return version_id, resumen.nodos_creados


async def sembrar(settings: Settings, anio: int, correo: str, contrasena: str) -> dict[str, int]:
    motor = create_async_engine(settings.database_url)
    try:
        async with motor.begin() as conexion:
            areas = await sembrar_las_areas(conexion)
            usuario_id = await sembrar_la_cuenta(conexion, correo, contrasena)
            ejercicio_id = await sembrar_el_ejercicio(conexion, anio, usuario_id)
            abiertas = await abrir_el_poa_de_las_areas(
                conexion, ejercicio_id, date(anio, 1, 1), date(anio, 12, 31), usuario_id
            )
    finally:
        await motor.dispose()
    version_id, nodos = await sembrar_el_pide(settings)
    return {
        "areas": areas,
        "ejercicio_id": ejercicio_id,
        "poa_abiertos": abiertas,
        "version_del_pide": version_id,
        "nodos_del_pide": nodos,
    }


def main() -> int:
    analizador = argparse.ArgumentParser(description="Siembra lo mínimo para usar la plataforma.")
    analizador.add_argument("--anio", type=int, default=date.today().year)
    analizador.add_argument("--correo", default=os.getenv("SEMILLA_CORREO", CORREO_POR_OMISION))
    argumentos = analizador.parse_args()

    settings = Settings()
    if settings.environment == "production":
        print(EN_PRODUCCION_NO, file=sys.stderr)
        return 2
    if not settings.database_url:
        print("DATABASE_URL debe estar configurada.", file=sys.stderr)
        return 2
    contrasena = os.getenv("SEMILLA_CONTRASENA", "")
    if len(contrasena) < LARGO_MINIMO_DE_LA_CONTRASENA:
        print(SIN_CONTRASENA, file=sys.stderr)
        return 2

    resumen = asyncio.run(sembrar(settings, argumentos.anio, argumentos.correo, contrasena))
    print(
        f"Sembrado: {resumen['areas']} áreas, el PIDE con {resumen['nodos_del_pide']} nodos "
        f"nuevos (versión {resumen['version_del_pide']}), el ejercicio "
        f"{argumentos.anio} y el POA abierto en {resumen['poa_abiertos']} áreas. "
        f"Entre con {argumentos.correo}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
