#!/bin/sh
# Render only the two project configuration variables, retaining native nginx variables.
set -eu
if [ "$#" -eq 0 ]; then
    set -- /usr/bin/nginx -g 'daemon off;'
fi
case "$1" in
    nginx|/usr/bin/nginx|/usr/sbin/nginx) ;;
    *) exec "$@" ;;
esac
export OIDC_CONNECT_ORIGINS="${OIDC_CONNECT_ORIGINS:-http://localhost:8180}"
export NGINX_DNS_RESOLVER="${NGINX_DNS_RESOLVER:-127.0.0.11}"
tmp=$(/usr/bin/busybox mktemp /etc/nginx/conf.d/.deepresearch-default.XXXXXX)
trap '/usr/bin/busybox rm -f "$tmp"' EXIT HUP INT TERM
/usr/bin/envsubst '${OIDC_CONNECT_ORIGINS} ${NGINX_DNS_RESOLVER}' < /etc/nginx/templates/default.conf.template > "$tmp"
/usr/bin/busybox chmod 0644 "$tmp"
/usr/bin/busybox mv "$tmp" /etc/nginx/conf.d/default.conf
trap - EXIT HUP INT TERM
/usr/bin/nginx -t -c /etc/nginx/nginx.conf
exec "$@"
