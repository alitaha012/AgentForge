import 'package:flutter/material.dart';

// The same palette as the web app (see DESIGN.md): warm paper, one teal accent.
class Tokens {
  static const accent = Color(0xFF3E6B7A);
  static const running = Color(0xFF4E7A5E);
  static const pending = Color(0xFFA9772B);
  static const fault = Color(0xFFA8484A);
}

ThemeData buildTheme(Brightness b) {
  final dark = b == Brightness.dark;
  final paper = dark ? const Color(0xFF1A1714) : const Color(0xFFF8F5EF);
  final surface = dark ? const Color(0xFF221E1A) : const Color(0xFFFFFDFA);
  final ink = dark ? const Color(0xFFF0EBE3) : const Color(0xFF241F1A);
  final rule = dark ? const Color(0xFF312B25) : const Color(0xFFE8E1D6);
  final accent = dark ? const Color(0xFF8FBCCB) : Tokens.accent;
  final scheme = ColorScheme.fromSeed(seedColor: Tokens.accent, brightness: b).copyWith(
    primary: accent,
    onPrimary: dark ? const Color(0xFF14262D) : Colors.white,
    surface: surface,
    onSurface: ink,
    error: dark ? const Color(0xFFDE8784) : Tokens.fault,
    outline: dark ? const Color(0xFF473F37) : const Color(0xFFD6CCBD),
    outlineVariant: rule,
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: paper,
    appBarTheme: AppBarTheme(
      backgroundColor: paper,
      foregroundColor: ink,
      elevation: 0,
      scrolledUnderElevation: 0,
    ),
    cardTheme: CardThemeData(
      color: surface,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(color: rule),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: surface,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide(color: rule),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: surface,
      indicatorColor: accent.withValues(alpha: 0.18),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(minimumSize: const Size(48, 48)),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
    ),
  );
}
