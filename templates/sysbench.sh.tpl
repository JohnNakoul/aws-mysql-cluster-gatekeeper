#!/bin/bash
MODE=$1
DB_HOST="127.0.0.1" 
DB_PASS="{{MYSQL_PASSWORD}}"

if [ "$MODE" == "prepare" ]; then
    sysbench /usr/share/sysbench/oltp_read_only.lua \
    --mysql-db=sakila \
    --mysql-user=root \
    --mysql-password=$DB_PASS \
    prepare
elif [ "$MODE" == "run" ]; then
    sysbench /usr/share/sysbench/oltp_read_only.lua \
    --mysql-db=sakila \
    --mysql-user=root \
    --mysql-password=$DB_PASS \
    run
else
    echo "Usage: $0 [prepare|run]"
fi