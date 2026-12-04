-- ============================================================
-- 0045 · La unidad de medida de la actividad del POA del area se escribe
-- Modulo dueno: modules/poa_institucional
-- ============================================================
--
-- Hasta la 0044 la actividad apuntaba al catalogo `unidades_medida` y el area
-- solo podia elegir entre lo que la Direccion de Planeacion habia dado de alta.
-- El area describe con sus palabras la evidencia que soporta la actividad
-- (minutas, proyectos, actas...), asi que ahora la escribe: la actividad guarda
-- el texto y deja de colgar del catalogo. El catalogo sigue existiendo para la
-- cedula del POA y para los indicadores, que no cambian.
--
-- LO YA CAPTURADO CONSERVA LO QUE SE IMPRIMIA. Las actividades que ya tenian
-- una unidad se quedan con el texto que el formato oficial les ponia: el
-- singular cuando lo programado en el ano suma 1 y el plural en cualquier
-- otro caso. Asi la impresion no cambia por la migracion.
--
-- NULO SIGNIFICA «TODAVIA NO SE ESCRIBIO». Un texto vacio o de puros espacios
-- no es una unidad: no entra, para que «falta la unidad» tenga un solo
-- significado.

ALTER TABLE poa_inst_actividades
    ADD COLUMN IF NOT EXISTS unidad_medida VARCHAR(100);

UPDATE poa_inst_actividades AS actividad
SET unidad_medida = CASE
        WHEN COALESCE((
            SELECT SUM(mes.meta)
            FROM poa_inst_programacion_mensual AS mes
            WHERE mes.actividad_id = actividad.id AND mes.incluido
        ), 0) = 1 THEN unidad.nombre
        ELSE unidad.plural
    END
FROM unidades_medida AS unidad
WHERE unidad.id = actividad.unidad_medida_id
  AND actividad.unidad_medida IS NULL;

ALTER TABLE poa_inst_actividades
    DROP CONSTRAINT IF EXISTS ck_poa_inst_actividad_unidad_medida_no_vacia;

ALTER TABLE poa_inst_actividades
    ADD CONSTRAINT ck_poa_inst_actividad_unidad_medida_no_vacia
    CHECK (unidad_medida IS NULL OR btrim(unidad_medida) <> '');

ALTER TABLE poa_inst_actividades
    DROP CONSTRAINT IF EXISTS fk_poa_inst_actividad_unidad_medida;

ALTER TABLE poa_inst_actividades
    DROP COLUMN IF EXISTS unidad_medida_id;
