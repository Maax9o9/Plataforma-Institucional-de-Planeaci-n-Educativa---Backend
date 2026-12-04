# Puertos y nombres del despliegue

Servidor `20.245.212.209`, Ubuntu 22.04. La máquina es **compartida**: ya sirve
`aprendia.upchiapas.edu.mx` con su propio nginx del sistema y hay otras cuentas
trabajando en ella. Por eso la plataforma **no publica ningún puerto nuevo hacia
internet**: sus contenedores escuchan sólo en `127.0.0.1` y el nginx que ya
existe es el único que recibe tráfico de fuera.

## Lo que queda expuesto a internet

| Puerto | Qué atiende | Quién lo usa |
|---|---|---|
| 22 | SSH | administración |
| 80 | nginx del sistema | redirige todo a 443 |
| 443 | nginx del sistema | `aprendia`, `pipe` y `pipe-api` |

Ningún otro puerto se abre por este despliegue.

## Lo que escucha sólo dentro del servidor

| Servicio | Dirección | Lo alcanza |
|---|---|---|
| Sitio de la plataforma | `127.0.0.1:8101` | el nginx del sistema |
| API de la plataforma | `127.0.0.1:8102` | el nginx del sistema |
| PostgreSQL de la plataforma | red interna de Docker, sin publicar | sólo la API |

## Nombres y a dónde van

| Nombre | Certificado | Destino |
|---|---|---|
| `pipe.it2id.cc` | Let's Encrypt | `127.0.0.1:8101`, el sitio |
| `pipe-api.it2id.cc` | Let's Encrypt | `127.0.0.1:8102`, la API |

Los dos nombres están en Cloudflare con la protección activada, así que no
resuelven a `20.245.212.209` sino a las direcciones de Cloudflare, y Cloudflare
reenvía al servidor. Eso significa dos cosas.

La primera: el navegador ve el certificado de Cloudflare y el servidor necesita
además el suyo, porque Cloudflare viaja cifrado hasta el origen en modo estricto.
Ese certificado del origen se pide a Let's Encrypt como cualquier otro, con una
sola salvedad en la emisión inicial: mientras el origen no tenga un certificado
válido, Cloudflare rechaza la comprobación del reto. Para la primera emisión se
baja el modo de cifrado a `Full` o se desactiva la protección del nombre unos
minutos, y al terminar se vuelve a `Full (strict)`. Las renovaciones siguientes
ya no necesitan nada: el origen tiene certificado válido y el reto pasa solo.

La segunda: todas las peticiones llegan con la dirección de Cloudflare, no con la
del visitante. Por eso los dos vhost incluyen `snippets/cloudflare.conf`, que
restituye la dirección real desde la cabecera `CF-Connecting-IP`. Sin eso, el
registro mentiría y el límite de intentos de ingreso contaría a toda la
universidad como un solo visitante, dejando a todos fuera al mismo tiempo.

Archivos de nginx, uno por nombre, más el fragmento que comparten:

- `deploy/nginx/pipe.it2id.cc.conf`
- `deploy/nginx/pipe-api.it2id.cc.conf`
- `deploy/nginx/cloudflare.conf`, que se instala en `/etc/nginx/snippets/`

Se instalan en `/etc/nginx/sites-available/` y se enlazan en `sites-enabled/`.
Siguen la misma forma que el vhost de `aprendia`: el reto de ACME se sirve desde
`/var/www/certbot` para que la renovación automática no tenga que parar nginx.

## Lo que ya estaba abierto y no es de esta plataforma

Revisado desde internet el 18 de noviembre de 2026:

| Puerto | Qué responde | Alcanzable desde fuera |
|---|---|---|
| 5432 | PostgreSQL, y contesta que no admite TLS | sí |
| 3000 | aplicación web de `aprendia` | sí |
| 8080 | API de `aprendia` | sí |
| 5433, 8082, 19999 | otra base, otro servicio y netdata | no |

La base de datos del puerto 5432 abierta a internet y sin cifrado es un riesgo
que conviene reportar a quien administra el servidor. No pertenece a esta
plataforma y no se tocó.
