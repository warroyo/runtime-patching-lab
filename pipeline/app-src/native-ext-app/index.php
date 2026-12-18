<?php
// Composer packages load from vendor/ in this volume. igbinary is a native
// extension (.so) built for this runtime line and loaded from ext/ in this
// volume (see the Deployment's -d extension=...), not from the runtime image.
require __DIR__ . '/vendor/autoload.php';

use Composer\InstalledVersions;
use GuzzleHttp\Psr7\Utils;

$data = ['line' => 'php-' . PHP_MAJOR_VERSION . '.' . PHP_MINOR_VERSION];
$roundTrip = igbinary_unserialize(igbinary_serialize($data)) === $data ? 'ok' : 'FAILED';
$ext = new ReflectionExtension('igbinary');
// Where the loaded .so really came from: the process's memory map.
preg_match('#\S*igbinary\.so#', file_get_contents('/proc/self/maps'), $so);

header('Content-Type: text/plain');
echo Utils::streamFor(sprintf(
    "native-ext-app on PHP %s: igbinary %s (%s, round trip %s), guzzlehttp/psr7 %s\n",
    PHP_VERSION,
    $ext->getVersion(),
    $so[0] ?? '?',
    $roundTrip,
    InstalledVersions::getPrettyVersion('guzzlehttp/psr7'),
));
