package br.com.fiap.auth.domain;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.junit.jupiter.api.Assertions.*;

class CpfTest {
    @Test
    void acceptsDigitsOrExpectedMaskAndTrimsExternalWhitespace() {
        assertEquals("52998224725", Cpf.normalize("52998224725"));
        assertEquals("52998224725", Cpf.normalize("529.982.247-25"));
        assertEquals("52998224725", Cpf.normalize(" 529.982.247-25 "));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "", " ", "52998224724", "5299822472", "529982247250", "12345678000195",
            "CPF52998224725", "529abc98224725", "529-982-247.25", "529 982 24725",
            "529.982.247/25", "00000000000", "11111111111", "22222222222",
            "33333333333", "44444444444", "55555555555", "66666666666",
            "77777777777", "88888888888", "99999999999"
    })
    void rejectsInvalidDigitsUnexpectedCharactersCnpjAndRepeatedNumbers(String cpf) {
        assertThrows(IllegalArgumentException.class, () -> Cpf.normalize(cpf));
    }

    @Test
    void rejectsNull() {
        assertThrows(IllegalArgumentException.class, () -> Cpf.normalize(null));
    }
}
