<?php
// App volume: no OS, no interpreter. The runtime image runs `php -S` with
// /app (this volume) as the document root.
header('Content-Type: text/plain');
echo 'hello on PHP ', PHP_VERSION, ' (', PHP_BINARY, ")\n";
