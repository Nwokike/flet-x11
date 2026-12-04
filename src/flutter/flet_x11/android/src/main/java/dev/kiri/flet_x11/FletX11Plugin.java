package dev.kiri.flet_x11;

import androidx.annotation.NonNull;

import io.flutter.embedding.engine.plugins.FlutterPlugin;

/**
 * Has no behavior of its own: it makes this package an Android plugin, so
 * Flutter includes its Gradle module and merges the lorie AAR's manifest,
 * resources and native libraries into the app.
 */
public class FletX11Plugin implements FlutterPlugin {
    @Override
    public void onAttachedToEngine(@NonNull FlutterPluginBinding binding) {}

    @Override
    public void onDetachedFromEngine(@NonNull FlutterPluginBinding binding) {}
}
