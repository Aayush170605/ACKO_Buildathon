index index.html;
# a quotation may be 5 MB, which is about 6.7 MB once it is sent as base64 text
client_max_body_size 8m;
# always ask whether a page changed, so a rebuild shows up on the next load
add_header Cache-Control no-cache;
add_header X-Content-Type-Options nosniff always;

# /database answers 404 outside development; the API decides that
location ~ ^/(api/|database$) {
    set $api http://api:8000;
    proxy_pass $api;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_connect_timeout 3s;
}

# the pages show "detail", so nginx's own errors are JSON too
error_page 502 504 @api_down;
error_page 413 @too_large;
location @api_down {
    default_type application/json;
    return 502 '{"detail": "Our claims service isn\'t reachable right now. Please try again in a moment."}';
}
location @too_large {
    default_type application/json;
    return 413 '{"detail": "That file is too large. Please upload one of 5 MB or less."}';
}
