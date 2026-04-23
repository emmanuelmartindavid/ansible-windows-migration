#!/bin/bash
set -e

SUCURSAL="${SUCURSAL:-unknown}"
STATUS="${STATUS:-unknown}"
ACTOR="${ACTOR:-unknown}"
WEBHOOK_URL="${WEBHOOK_URL:-}"
TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')

if [ "$STATUS" = "success" ]; then
    COLOR="00FF00"
    EMOJI="OK"
    TITLE="Migracion Exitosa"
else
    COLOR="FF0000"
    EMOJI="ERROR"
    TITLE="Migracion Fallida"
fi

echo "========================================="
echo "$EMOJI $TITLE"
echo "  Sucursal: $SUCURSAL"
echo "  Estado:   $STATUS"
echo "  Ejecuto:  $ACTOR"
echo "  Fecha:    $TIMESTAMP"
echo "========================================="

if [ -n "$WEBHOOK_URL" ]; then
    curl -s -X POST "$WEBHOOK_URL" \
        -H "Content-Type: application/json" \
        -d "{
            \"@type\": \"MessageCard\",
            \"themeColor\": \"$COLOR\",
            \"summary\": \"$TITLE - $SUCURSAL\",
            \"sections\": [{
                \"activityTitle\": \"$TITLE\",
                \"facts\": [
                    {\"name\": \"Sucursal\", \"value\": \"$SUCURSAL\"},
                    {\"name\": \"Estado\", \"value\": \"$STATUS\"},
                    {\"name\": \"Ejecuto\", \"value\": \"$ACTOR\"},
                    {\"name\": \"Fecha\", \"value\": \"$TIMESTAMP\"}
                ]
            }]
        }" > /dev/null 2>&1 || true
fi
