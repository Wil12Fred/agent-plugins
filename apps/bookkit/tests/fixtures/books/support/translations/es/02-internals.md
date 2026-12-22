# <a id="2"></a>2 Por dentro
<!-- audience: dev -->

## <a id="2.1"></a>2.1 Tablas

La tabla `clubs` lista 412 sedes; se cuentan con
`SELECT count(*) FROM club_sites`. Las restricciones están en [1.2.1](01-basics.md#1.2.1). Cada
fila de `club_sites` pertenece a un club y guarda su propio horario y personal.

```definition
id: def-club
term: club
text: Una fila de la tabla `clubs`.
```
