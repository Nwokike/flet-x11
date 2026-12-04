import 'package:flet/flet.dart';
import 'package:flet_x11/flet_x11.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Extension is a FletExtension', () {
    expect(Extension(), isA<FletExtension>());
  });
}
