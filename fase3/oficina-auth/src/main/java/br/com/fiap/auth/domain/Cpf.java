package br.com.fiap.auth.domain;

/** CPF validation independent of transport, persistence and frameworks. */
public final class Cpf {
    private Cpf() { }

    public static String normalize(String value) {
        if (value == null) {
            throw invalid();
        }
        String candidate = value.strip();
        if (!candidate.matches("[0-9]{11}|[0-9]{3}\\.[0-9]{3}\\.[0-9]{3}-[0-9]{2}")) {
            throw invalid();
        }
        String digits = candidate.replace(".", "").replace("-", "");
        if (digits.chars().distinct().count() == 1
                || checkDigit(digits, 9) != digits.charAt(9) - '0'
                || checkDigit(digits, 10) != digits.charAt(10) - '0') {
            throw invalid();
        }
        return digits;
    }

    private static int checkDigit(String digits, int length) {
        int sum = 0;
        for (int i = 0; i < length; i++) {
            sum += (digits.charAt(i) - '0') * (length + 1 - i);
        }
        int remainder = sum % 11;
        return remainder < 2 ? 0 : 11 - remainder;
    }

    private static IllegalArgumentException invalid() {
        return new IllegalArgumentException("CPF invalido.");
    }
}
