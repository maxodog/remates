# Remates de propiedades en Chile

Dashboard de remates de propiedades con historial. Fuente: avisos de clasificados.cl (El Mercurio, Legales y Públicos).

- `index.html`: dashboard (vistas Activos e Historial, filtros de selección múltiple).
- `data/remates.json`: todos los remates vistos, con fecha de primera y última aparición y estado (`activo`, `fecha pasada`, `retirado`). El campo `precio_cierre` queda vacío: la fuente no publica el precio de adjudicación.
- `scripts/update.py`: lee el listado, interpreta cada aviso y actualiza el historial. `scripts/test_update.py` lo prueba.
- `.github/workflows/actualizar.yml`: corre de lunes a viernes, actualiza los datos y publica el sitio en GitHub Pages.

## Puesta en marcha

1. En el repositorio: Settings → Pages → Build and deployment → Source: **GitHub Actions**.
2. En la pestaña Actions, ejecuta una vez «Actualizar remates y publicar» con Run workflow.

Los remates agregados automáticamente se leen del texto del aviso con reglas simples y se marcan en la columna Notas: verifica cada dato en el aviso original.
