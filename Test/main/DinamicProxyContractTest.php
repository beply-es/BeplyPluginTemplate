<?php

declare(strict_types=1);

namespace FacturaScripts\Test\Plugins\BeplyPluginTemplate;

use PHPUnit\Framework\TestCase;
use RecursiveDirectoryIterator;
use RecursiveIteratorIterator;

/**
 * FacturaScripts genera Dinamic\Lib\X como "class X extends Plugins\<Plugin>\Lib\X".
 * Una clase final en Lib/ hace que ese proxy dé un error fatal en cuanto se use (DIN01, BEP-4374).
 * Origen: BeplyComisiones testLibClassesAreNotFinalForDinamicProxies.
 */
class DinamicProxyContractTest extends TestCase
{
    public function testLibClassesAreNotFinalForDinamicProxies(): void
    {
        $root = dirname(__DIR__, 2);
        $lib = $root . '/Lib';
        if (!is_dir($lib)) {
            $this->assertDirectoryDoesNotExist($lib);
            return;
        }

        $checked = 0;
        $files = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($lib, RecursiveDirectoryIterator::SKIP_DOTS));
        foreach ($files as $file) {
            if ($file->getExtension() !== 'php') {
                continue;
            }
            $checked++;
            $relative = ltrim(str_replace($root, '', $file->getPathname()), '/');
            $this->assertDoesNotMatchRegularExpression(
                '/^\s*final\s+(?:readonly\s+)?class\s+/m',
                (string)file_get_contents($file->getPathname()),
                $relative . ' no puede ser final porque rompe los proxies Dinamic\\Lib\\* (DIN01)'
            );
        }
        $this->assertGreaterThanOrEqual(0, $checked);
    }
}
