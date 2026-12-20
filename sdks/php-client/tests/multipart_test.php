<?php

require dirname(__DIR__) . '/vendor/autoload.php';

use GuzzleHttp\Handler\MockHandler;
use GuzzleHttp\Middleware;
use GuzzleHttp\Psr7\Response;

class TrackingUploadStream
{
    public static $closed = false;
    public $context;
    private $data = 'hello';
    private $position = 0;

    public function stream_open($path, $mode, $options, &$opened_path)
    {
        $this->position = 0;
        return true;
    }

    public function stream_read($count)
    {
        $chunk = substr($this->data, $this->position, $count);
        $this->position += strlen($chunk);
        return $chunk;
    }

    public function stream_eof()
    {
        return $this->position >= strlen($this->data);
    }

    public function stream_stat()
    {
        return ['size' => strlen($this->data)];
    }

    public function stream_close()
    {
        self::$closed = true;
    }
}

stream_wrapper_register('track', 'TrackingUploadStream');

$client = new class('test-key') extends DifyClient {
    public function recordRequests(array &$history): void
    {
        $stack = $this->client->getConfig('handler');
        $stack->setHandler(new MockHandler([
            new Response(200, [], '{"ok":true}'),
            new Response(200, [], '{"ok":true}'),
        ]));
        $stack->push(Middleware::history($history));
    }
};
$history = [];
$client->recordRequests($history);

// Opening a later file fails: the already-opened stream is closed and no request is sent.
$thrown = false;
try {
    $client->file_upload('test-user', [
        ['tmp_name' => 'track://file', 'name' => 'first.txt'],
        ['tmp_name' => dirname(__DIR__) . '/missing-file.txt', 'name' => 'missing.txt'],
    ]);
} catch (RuntimeException $error) {
    $thrown = true;
}
if (!$thrown) {
    throw new RuntimeException('file_upload must throw when fopen fails');
}
if (!TrackingUploadStream::$closed) {
    throw new RuntimeException('file_upload leaked an opened stream after fopen failed');
}
if ($history !== []) {
    throw new RuntimeException('file_upload sent a request after fopen failed');
}

// A successful upload closes the stream after Guzzle finishes the request.
TrackingUploadStream::$closed = false;
$client->file_upload('test-user', [
    ['tmp_name' => 'track://file', 'name' => 'file.txt'],
]);
if (!TrackingUploadStream::$closed) {
    throw new RuntimeException('file_upload leaked the upload stream');
}
if (count($history) !== 1 || $history[0]['request']->getUri()->getPath() !== '/v1/files/upload') {
    throw new RuntimeException('file_upload request changed');
}

// audio_to_text uses the same multipart cleanup path.
TrackingUploadStream::$closed = false;
$client->audio_to_text([
    ['tmp_name' => 'track://audio', 'name' => 'audio.wav'],
], 'test-user');
if (!TrackingUploadStream::$closed) {
    throw new RuntimeException('audio_to_text leaked the upload stream');
}
if (count($history) !== 2 || $history[1]['request']->getUri()->getPath() !== '/v1/audio-to-text') {
    throw new RuntimeException('audio_to_text request changed');
}

echo "Multipart upload stream checks passed.\n";
