import 'package:flet/flet.dart';

/// Packaging-only Flet extension.
///
/// The native display is an Android Activity shipped by the `lorie` AAR, not a
/// Flutter widget: Termux:X11's UI is an Activity, and its renderer is coupled
/// to that Activity. Flet build still needs a Flutter plugin package so the AAR,
/// its manifest components, resources and jniLibs are merged into the app. This
/// class exists only to satisfy that plugin contract.
class Extension extends FletExtension {}
