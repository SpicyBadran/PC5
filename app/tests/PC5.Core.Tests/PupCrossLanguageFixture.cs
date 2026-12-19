using System.Globalization;
using Pc5.Core.Firmware;

namespace Pc5.Core.Tests;

/*
 * GENERATED FILE -- do not edit by hand. Source of truth: tools/pup_fixture.py
 * Regenerate with `make pup-fixture`.
 *
 * Every expectation below is the *Python* reader's verdict on the same bytes, produced by
 * tools/pup_format.py from a blob written by tools/mkpup.py. The point of pasting them here is that
 * the runtime reader and the offline analyst must reach the same conclusion from the same input: two
 * hand-written parsers of an under-documented format drift towards different leniency, and no
 * single-language test sees it. If a rule changes, regenerate this file and say why in the commit.
 *
 * `PupCrossLanguageTests` consumes the table below; `tests/test_pup_format.py` re-derives this whole
 * file from the Python reader and fails if the text here no longer matches, which is what stops
 * someone from editing an expectation here to make a C# change pass.
 */
public static class PupCrossLanguageFixture
{
    /// <summary>One case: the bytes, the file size to claim for them, and what the other reader decided.</summary>
    public sealed record Case(
        string Name,
        byte[] Bytes,
        long FileSizeBytes,
        PupContainerVerdict Verdict,
        double? TableEntropy,
        int? TableSampleBytes,
        string[] LayoutsConsistent,
        string? DeclaredSha256,
        long? DeclaredPayloadBytes,
        PupTableEntry[] Entries,
        long? HashCeilingBytes,
        string? ExpectedOidSha256,
        string? ComputedSha256,
        PupIntegrityState IntegrityState);

    public static readonly Case[] Cases =
    {
        new(
            "pointer_repo",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAw3FQRLCIAwAwHtf0Q9YEgIp9DcEgmVGbUewB1+ve9lL370dr3kf4+ybMfc2bo/a",
                "l//7R5Z8PE0/NZsLp6OVue/Jet6c1QTqUypIjAoxBFqLA/RrYMoue4wVRDKzClAGVySlShQFmKpM",
                "vX11RmeJ4+ogTD/FJStwhwAAAA==")),
            135L,
            PupContainerVerdict.PointerOnly,
            null,
            null,
            Array.Empty<string>(),
            "42ea0e5aad1361e098837d40157863c4c519f0bbc66eb03c04dbaaf339b063fb",
            1423697408L,
            Array.Empty<PupTableEntry>(),
            null,
            "6e8f5a459551316397f1946cce4d540a56c0b790854c2c0d94c442ca86e73b42",
            null,
            PupIntegrityState.NotAPayload),
        new(
            "pointer_reordered",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAytLLSrOzM9TyCgpKSi20tdPzyzRzUkr1gPSGaVJesn5ufrFBanJ+mWGXMWZVakK",
                "poZGXPmZKQrFGYlGpmZWiRQCLgCKDEHsgAAAAA==")),
            128L,
            PupContainerVerdict.NotAPup,
            null,
            null,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "cfa963560c405e9b8f394c330dd810575638a8ffe631d4778e93c23fecaa07cc",
            "cfa963560c405e9b8f394c330dd810575638a8ffe631d4778e93c23fecaa07cc",
            PupIntegrityState.Match),
        new(
            "pointer_with_junk",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAytLLSrOzM9TyCgpKSi20tdPzyzRzUkr1gPSGaVJesn5ufrFBanJ+mWGXPmZKQrF",
                "GYlGpmZWSRQCruLMqlQFU0MjrtSKkqJELgDTx924hgAAAA==")),
            134L,
            PupContainerVerdict.NotAPup,
            null,
            null,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "7258bf3887936130e23f091959ca429d7a06c4d8d1aa92c8c3bf79b42a7ca135",
            "7258bf3887936130e23f091959ca429d7a06c4d8d1aa92c8c3bf79b42a7ca135",
            PupIntegrityState.Match),
        new(
            "not_a_pup",
            Blob(
                "H4sIAAAAAAACA/PzD3BlGAWjYBSMglEwCkbBiAMAltbEVgQIAAA="),
            2052L,
            PupContainerVerdict.NotAPup,
            null,
            null,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            null,
            null,
            PupIntegrityState.NotRequested),
        new(
            "empty",
            Blob(
                "H4sIAAAAAAACAwMAAAAAAAAAAAA="),
            0L,
            PupContainerVerdict.NotAPup,
            null,
            null,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            PupIntegrityState.Match),
        new(
            "digest_mismatch_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAEM3EgApAYh+Q+AHBpqEBLo4hroZ6AaEBDKNgiIMAZ9PgSL+RQ47G",
                "OCoAAGLgajkABAAA")),
            1024L,
            PupContainerVerdict.HeaderReadable,
            1.554,
            976,
            new[] { "slb2-2013" },
            null,
            null,
            new PupTableEntry[]
            {
                new PupTableEntry(0, "PS5UPDATE1.PUP", null, 512L, 240L, 0U)
            },
            null,
            "0000000000000000000000000000000000000000000000000000000000000000",
            "418d21a514cfbb2a984a08f074e49f815e6b20c144521f6a3b55bc43e4d884f2",
            PupIntegrityState.Mismatch),
        new(
            "ok_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAJiBmZkAFILkPSPyAYNPQABfHEFdDvYDQAAYMADLDBpt6I+zqR8HA",
                "ggBn0+BIv5FDjsY4KnB0Ih+Oht7QBwDeBmsqAAYAAA==")),
            1536L,
            PupContainerVerdict.HeaderReadable,
            1.488,
            1488,
            new[] { "slb2-2013" },
            null,
            null,
            new PupTableEntry[]
            {
                new PupTableEntry(0, "PS5UPDATE1.PUP", null, 512L, 240L, 0U),
                new PupTableEntry(1, "PS5UPDATE2.PUP", null, 1024L, 60L, 0U)
            },
            null,
            "e4d16dc04d03eff0479a58298adaa0c3930fb5c28003e1646dd03f20e981087c",
            "e4d16dc04d03eff0479a58298adaa0c3930fb5c28003e1646dd03f20e981087c",
            PupIntegrityState.Match),
        new(
            "trunc_2013_header_only",
            Blob(
                "H4sIAAAAAAACAwv2cTJiZIAAEA0AaKXPZhAAAAA="),
            16L,
            PupContainerVerdict.Truncated,
            0.0,
            0,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "140c1a82c1e337d05b204c3515fbdbe751a21d592c79930a2fbd1fac8c373aa0",
            "140c1a82c1e337d05b204c3515fbdbe751a21d592c79930a2fbd1fac8c373aa0",
            PupIntegrityState.Match),
        new(
            "trunc_2013_count",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAFiBmZUAFIDkJJL6bgZ6Tpx8DTsCErt4Qv3pmdPVG+NWzoKkHAGjA",
                "lJvAAAAA")),
            192L,
            PupContainerVerdict.Truncated,
            1.216,
            144,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "06ab3edc74c8d87db44300c2dbebba32e54280322bb582aa10f178f0124f8ddc",
            "06ab3edc74c8d87db44300c2dbebba32e54280322bb582aa10f178f0124f8ddc",
            PupIntegrityState.Match),
        new(
            "noise_names_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAEM3EgApAYh+Q+fUN+BAjwygYUiDA2TQ40m/kkKMxjgoAWeg0kAAE",
                "AAA=")),
            1024L,
            PupContainerVerdict.TableUnreadable,
            1.687,
            976,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "d0204424a3f8791f9314a151c6cf06180a7600bd77d7c1c29d725539d2115282",
            "d0204424a3f8791f9314a151c6cf06180a7600bd77d7c1c29d725539d2115282",
            PupIntegrityState.Match),
        new(
            "name_overflow_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAEM3EgApAYh+Q+MEe/kEhegGhAQz5ZalFaTn55bpJlSWpxboZqUWp",
                "DKNgqIEAZ9PgSL+RQ47GOCoAAI27uJsABAAA")),
            1024L,
            PupContainerVerdict.TableUnreadable,
            1.719,
            976,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "916b0191fb098922cf35e5a8663c2cbf8a33702e25008573b85bc50b65d93279",
            "916b0191fb098922cf35e5a8663c2cbf8a33702e25008573b85bc50b65d93279",
            PupIntegrityState.Match),
        new(
            "duplicate_names_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAJiBmZkAFjDAJKAh29HXVCwgNYMABmEhUPwoGFjiOghENnEbBiAYA",
                "VQZwXQAGAAA=")),
            1536L,
            PupContainerVerdict.TableUnreadable,
            1.68,
            1488,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "733ba1dc724690139c4682c069a23ae0ae693cf2d3993868b17b6813a702d60d",
            "733ba1dc724690139c4682c069a23ae0ae693cf2d3993868b17b6813a702d60d",
            PupIntegrityState.Match),
        new(
            "zero_version_2013",
            Blob(
                "H4sIAAAAAAACAwv2cTJigAJGIGZiQAUgMWRBRz0nTz+GUTBcgOMoGNEAAGQDUgwABAAA"),
            1024L,
            PupContainerVerdict.TableUnreadable,
            1.04,
            976,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "53f10ee6391169e6e38c0a76bb87bf1260abef03d9f0be22d71060951d12e3d0",
            "53f10ee6391169e6e38c0a76bb87bf1260abef03d9f0be22d71060951d12e3d0",
            PupIntegrityState.Match),
        new(
            "huge_count_2013",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAARiYGBiYGVACWQxJ01HPy9GMYBcMFOI6CEQ1Gc8AoGAUjFwAA8EZV",
                "3QAIAAA=")),
            2048L,
            PupContainerVerdict.TableUnreadable,
            0.845,
            2000,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "4548e805bd897bedec6e7294274474cbbc667632228fb84768e5d6872f805929",
            "4548e805bd897bedec6e7294274474cbbc667632228fb84768e5d6872f805929",
            PupIntegrityState.Match),
        new(
            "uint32_max_count_2013",
            Blob(
                "H4sIAAAAAAACAwv2cTJiZICA/0DAxIAKwHJIgo56Tp5+DKNguADHUTCiAQCmhzwWAAQAAA=="),
            1024L,
            PupContainerVerdict.TableUnreadable,
            1.04,
            976,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "c0e7a3ee1e591970e7ede5084c38e25285087847936d4c0d78ae889989ded99a",
            "c0e7a3ee1e591970e7ede5084c38e25285087847936d4c0d78ae889989ded99a",
            PupIntegrityState.Match),
        new(
            "short_blocks_2013",
            Blob(
                "H4sIAAAAAAACAwv2cTJiZIAARihGBmA+E4LvqOfk6ccwCoYLcBwFIxoAAAadQXYABAAA"),
            1024L,
            PupContainerVerdict.TableUnreadable,
            1.04,
            976,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "53a3db93ea9ab95631b32ad18e77a59a87e7b0a1ea14f31e78dacab7647deaf8",
            "53a3db93ea9ab95631b32ad18e77a59a87e7b0a1ea14f31e78dacab7647deaf8",
            PupIntegrityState.Match),
        new(
            "ok_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwv2cTJiZIAAJiA2gLIZ+BiwAwEozYFGM0EoVnT1DlCaBY3mYhgFgwB4j4JRMApG",
                "wSgYBaNgxIGwUTAKRsGIBQC773siAA4AAA==")),
            3584L,
            PupContainerVerdict.HeaderReadable,
            1.384,
            3536,
            new[] { "slb2-2026" },
            null,
            null,
            new PupTableEntry[]
            {
                new PupTableEntry(0, null, 4096UL, 512L, 2048L, 5U),
                new PupTableEntry(1, null, 16384UL, 2560L, 1024L, 0U)
            },
            1024L,
            "796ebf53d83115f00f19abcedbd6e987a8617b3c515ba696e2270d6f840fde95",
            null,
            PupIntegrityState.NotComputed),
        new(
            "data_size_above_int64_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3KsQ2AIBRAwa8TOIpxA6ntWIjRiSEUsAHkrnnNy196jmj+3jEoMevzNfUMFvQC",
                "AAAA26uqmbuaABIAAA==")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            0.483,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "a1f4eb60463ed17e682535c8618018dfe4edee3f70154d196684e0bee2e749a3",
            "a1f4eb60463ed17e682535c8618018dfe4edee3f70154d196684e0bee2e749a3",
            PupIntegrityState.Match),
        new(
            "opaque_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACAwEAEv/tU0xCMgEAAAAAAAAAAQAAADAAAAAAAAAAABIAAAAAAAAAAAAAAAAAAAAA",
                "AAAAAAAA5+Oo6gsobH/gq/kchxlx5LeguFhBShc1Nhxb2PofzmKOZ7aXLJeD7MEoc74zFvkM0N59",
                "nYVeHxBtkTBQJZfYHw8LhxJrTJSH2SazyWUUyjbU1pqnbDS8NHnWSG6rRug0lflEQ+kxLJ4mtYK1",
                "L4REb8w5eK+6Scsevzpvdk/iyb8Kqw7CriSwm9w0+aCUJTbwtXEEcjSaPEUWtOZ9yctuF/68zjnY",
                "S/FYB96DkWMDmcF7uGE9ngBU18sF7GVIlJHGAM+fkPu0eKaeMJHYP3pNo3/1gU/Q3k0kVUlmoxab",
                "tG+HcJZ/1N7mOqadqcdP0PezHWfPTwHXuuCTnkxv0O8kLW7DuwkyQUQOaK/lJW4yZA82vkRJbs9F",
                "wsp6q6Y08MvXv94ft+vqzlTCrtUBkwPg/h/1Ww2libJxNeV1pWH6e2i/455Ak668VbjRoD6sIPX3",
                "G/7oKIvPKp8nyQuJSCvQ/HV3Jc2DD3Bo20C6rNMsxYSaYlyoJj3x7t88+Qdzvz1PZhnuCncIRAnU",
                "XPklWkSrcG0bpfIayNmZGypdmbS5XuePdnjvBv6cxaLFLrl7/7RtqbALvP2FIo2IrZpoDW8WzNP6",
                "9/Q5L8Ba5sF2xvHUkeDllbxLCjN1PI41rkntFzI+ZcrLqqZdfD+xZELlrkF9hjjs93wzRW024A2y",
                "wRwIB+b7Efj2FjMfNRj/HplP2P/+5gS8l9r7iItvhdBHYtQkCaWfmVgGAs0J2uUPivBR0A2RzHuN",
                "g7SBP0g/kNOmvE7ENs2957opz7csO/+y6QwSWVqOhSWgVjhRxlPqEnjgMk7htuF/pr3bIcztNybh",
                "V74PF3EXdrPfSys1+m+PGDw6xIEIy4s8auM90J6uXK5wYzXtd7AXmaZb90JM+1+ZG0CoWuqrLjmi",
                "aAYOa1tdbc7Mo1je6gC4H2705J1fKrUOwmzf2+6TCMocKKgRVIHNJ7R3i9NxageWOuvssnin/gr2",
                "p4l4VWMjqT99ONCs/3pNjWyYh1B0a6D8aZfARCepYfOm1oyEJZqxxVhPcOgBLNqq3m9TIItZ366N",
                "CShdqn+RKp0ZsHAHeaBjEzl3I9E0J47Ul9+VIR1Rncjo8YMmYgLwcwuMGSQgRiUP090V6EEn4qao",
                "4lgQZqQh/235zySKkHmz353rxxD9HYsk3XDVV0SaAJ71ddYX5Yh39bn9qcn/MfzGn3LNnr6IdHlL",
                "RWmQLmDArz/0zqskxksQ3LMb6LzSeai/oSMCmdFv1xbS1TTO0SE651JEam5o7HTMbECk3T057IiJ",
                "m6FTiQ39IDtKk42QE/zJgBXsrR1Abzd42k4GTirB/K4m4mwlTnixNPTud7FWGobrvoVVyRiWl5hQ",
                "9e4lETmDnIiyr33Jf1Q08shcyq4Xw2TiniyPLFEvUIDXdOlaT3svyLYeM7N5FvptLI48yRVcQbFC",
                "42C77XssuOw7Ru5aeIsVzhEInio4IfQzuLr82jA23T7GntQ7Km1/lfkHU68ewBboa8XUUtWb353z",
                "j0p49ouUCUBp1JR/uCRdFWu5a2rKa5FOJLt/BDT+u2LMLLeTKKPKI1X3UM+ccDnzCw3OIjj52H2r",
                "egshjUAMR06RiRl37EkuG3j6tazqUbUochHSydDDZGN+9eW0lFpWEMN+UeYy8ZLDrVwCgKe0yavB",
                "WBU0BPY6EHZyK3YxoKikvqRbuF4zHEC0E0JBGcXBvkBXJM+j6rjmRd9Pdf7c2EqlgLIhFt8DlTTl",
                "Ufu1uxB17AZ+dCo4Dm8LetcL5p/KvV1UXnWdiKlDMeihAjn3ql76q96zfofKx7XWc8BAw0U5WrHG",
                "RXXP32UtfMHwgBQNu4X+/xJy7bWwuYHltLj15mOtCsxYetnvn4YSPzo5L4e0aezP/fGDHjN9c092",
                "rl3HJFItHw1/2G62E1Nu93NZ5SaoT3SfObNyB9VnuXak2hpwVNXtFgCxrxRmThWLkII+XGfkkA70",
                "x9/YCcU01MO4NQ3Q7A0e2hXaZMX3ynoivUKzBaJillqbEEAz56YhSOHWTYtqvNDOE7DHiZJHy8WE",
                "1477nXVZPWUfe0Y2AKGPJYijCraPlBNTbhSUKYs01/Qynnl/CCNy+Ow77K+xVAhsfXXGDJNFdSXr",
                "N/IqW/5qUlpAyRwt4OCTdsnFRioFrojJ+JOScX94Rnk9FPGrg1LmlymA5nB+qmlgql2HdaTD2Eqc",
                "Jqy81mwU94oW1bqf0xDmDxzgkEzDgqI7LsExcOT6IuIA4oFICJETJE1hKIZ4dc4y83EcE05FdOeY",
                "CQbUL7BF+3JFDMEiXK7trx0/dXXOcLLWI7J1d3vPokuHsb2Jse/EZyRLuqXf3LCNsnZj0DYEd2vf",
                "XHZyFqrr8aZn0sesJ4Do6eri80kY/UV8tRqvvEXKexZfavhzp+VkKI6/UhFSN040e1TYzs5RgMKe",
                "GOLWuiSzf1/dZB4uhxAB2q5wGeIvIvUnU/3mcPn0+txquS9ldBPDd7YIRv+j/OyLGnCpZxXS+8XT",
                "/nJjb2ywfAAuEZCi/ElQRyMQ84hGqeyO4S9Tdx0w+wP2h4p84sYw+2dBIJQqJzeuE2fPj8aJQvJ1",
                "iAqM6UwkQBmOHXAUBDf6P//+2K1qgjx94+QHne4hdycEdfwZLXSW/pFlYAaF83lREJIo9yJBk5Oh",
                "br5+IG8Aguow2KL+pweVnF9bcTGXWTfRrtEjX8gK4UN8cygPKm8pgAywq5uXgLjTZgk4dBDPDa7t",
                "OntUE7bmc7JdQnIqcToSNIsnphRNjrgv/oIPZ54ADbGcHwF45QHyiNdesZLaFi48KBjUq635A/mD",
                "VYOFSCungYKoSBQfjxlHSOlgOI3pjRJHoBA6PELb7lRHZMY8cHhgGejopvFa4GzYQKX/uu2QyjyT",
                "GsMee9zwaR8ceAMsNiOxF+z5Xtx2FkahH79bh60ugtuhLxsiyMuf/b7RHPLVoMcAnUfBy10tYrxS",
                "glCs5FYh9tb3zo4t+pSsuV/mB0uYceFGXQUZVE5RwXzGMNd/TZYc8LiAjTc8fl2BhameSxf048qW",
                "0b7ceHDdZ8feD/k6fqIpQ85UDPyC1+81TNxcH+JpRDbMnFR35AUov2D+ZfkReFa0+tKJSPo/vpQE",
                "AML2YD4Xcpjzw+inrzMnR9Lf0SGBvQW2E1gu7IX2pkvDOX/KxDtMjI4qMIexYzrDhTKHXJ3XROR+",
                "sUzqSZ5Zrp6PwCo3raJspFGHnOWocAlpCU7ryElIAIfKGLTPmXonLpCkQWkssq4M+9dEUUjkzs+/",
                "zyhIgGthSOi2KUFXSXU/LQ0s2gUWeT1wmxIoacVUK+smR7CjFtidOhY+uk5urkBujx0WEmFZuA9T",
                "VelQ1/Mz6/cr2f7kd6qh+/Xft/QrYfndpfqebr56O4vnycN1hYWiObnz6G+70BZtpDI341J4Fsan",
                "yjFrHsr2+x20p7s4Gh0+lcIQw3Y/zUJdBZbq9nVcrY11w2JzqE+07B7GVC/uhQTznu/7YHNPd/oD",
                "2CF1aZvrqzGbveLdEXowIyB+BS2kB3dm3Px8comSj40lsnYExsFffAF2lK9mSPsbrf5M9IJgTJcQ",
                "bG6l63yEF8i0rY0t8oTtod0AsJrXGPFalFe2XmsPR/JtsbdFrO5CqTNpmvAsRTuOK3iQCgdjjFn4",
                "kW7obQRO6e3r/olYyudyYLTqOoW2DjJUExYyhxQoGj5Y4KMYdPnmSJgnychXMveBN1lRxBwpNHMz",
                "oB9OpzXSWG1M/4gHO+P2f+/DVOxoztEc6n9STGHtWx+/6LkRuho+/j7Dcphi5gQDyagUdEZv+xJO",
                "Cr5PWlnl70uc6Jp400yM7XabhsOKAMrr9kNcPAv2mlirsi8CJyEZNKXAhK2lulcp0f4vuJAcnxAy",
                "Y+InqQa5vbVIlDnk/p5lUcoaRBn6BItCuTSTrVU1+yxx8KdG9K8t0c+rIy563e6yfIXJWouvhRwh",
                "iGjMQrWjkKrmoUkbafFtWGrbPzvaJcSOX8KJoGrdmjw3O4h3eQkr4+6CZ2cJ4Y7KNnRpTKwKfvw4",
                "HbEuRYkf+xGkrCiSE7drAkb9p9CTg9jPyvJZxcfu/eQawe+gnxkX66pefuClHIbQoCLpOzl64njY",
                "cJZ30jg3kFFc5UAG3VqA0Zaz8ldcLKxAcXNho+licxfXTbsdAgaJb4yu8UPt6qvh0W5ujY4P48FM",
                "Jq1K9fdsVgBvuHFtJTg93t8cdw0xf3nh0fySrEDC2wJw1Q70oF1oYppQyUVcIpPW4wTC9LtRuJHf",
                "4Il2ENd1btrqs6V8ZnNaVMLxoZ0R43KG24Sh+LkA/u0BWlGQhxilUTvmhSqWq0bum9VBCcdYGog3",
                "XZJ3tmOKoXiGlT6HxEly/8Oca59p7T43lt797NHQS6nWVANHTEftoibrOhAoXRlGN3vPFaYvYtsX",
                "yvtEpiu/P2eQ8Mm9lWrRqnm0whUAzYxaOJuId5qUnjkcbrT6M8+9KkpvYnptGKeYs2x3Tx3tZ+8j",
                "t5QYh8XvB5ky2dnMmzkBA2v18vub0k171U4dDKCI3JlGHzlMMoC9wleKGygh7hwOWTSZareukVNP",
                "fHGEcMVqhgZe22Vbls/xJCu3kw7VH99yYDxOYOc18QxQ/g59QbijMgOSdHwnOL5q/iOMrx797Lq3",
                "EtPxGFV4nCoG8NRUVJ8m4+5ZQeVnI2c/0Jv9Z4trXTJHoDR9EyXmOCjJ5hDtx/0RTURVopAxJobW",
                "7sBiEHC3fzrv/jFNyfcl4dLGrSHAP8SQ32n7oQinFpDMCMGy4xrd/N05RZecp/uD7mTCESKV27yn",
                "G6tefvuLnlBEBOOCL7MR2FjpHreroJ5pvEuZySc0Q1ERuQ3/0NDbMxeqkbLQGZ7d71ADVyRCnkIZ",
                "ElaZnBdw8C3w+Bf57PyrseKNbEcCVwh+cIa9/SoN9BxKV62q6r3NNWf3vkfnFeYoMeSa0yuMN7PB",
                "nl3PsYuRHdSYkI/HI+rxhOwS6fc8icJO81LzgP9M3dHn8sLrEPatLJa1bg2CLUnPceKsFfj/PCVW",
                "qK4ur0ap1XqXA0bclJNKc9EtJBazYxyWS53H7bTXNqXqJvx6G9cJSdf+jJ51Yudbw4XndvGRJOvv",
                "wJYlkoTMZiH0kKsbeYT1Lf7sVilXAO64koPsx72ibj8MJdN8aZA9+HoWOq6WgokNpsIrA/jnUNBQ",
                "2l0zV96YCbcdo11HJvgikOPvk3yKheD5rJ2qLNgwmxuTk3P2wdk01/eLX4l/7BeT2qyNwXSumETP",
                "w07rtUyn3eP4GJMPtCa+4rY+SpyctjUIqCo9pCUJJDGY0H/lJjbSsHwvQVPe3UK1k21MwAHRFlJy",
                "tXc3NT6S4H0aVEJC3c4bWzKWtA75ozXunjN2pL+RqXR5+DPweFjl9cmhsDG3drN7ypJWAiUUD6Jv",
                "zXGVWLwEBjWV72ugMvrzX6fFbFUngXPRGzx05Np17Ka35F+aZxFaSVcQqjrhc6anhfZaYb7A4Wzh",
                "jje4ZsvvricoN2GoCDNhXHiD7fB6KZmU16TIlY5r8D0IiYAL5GSLUb1uwql2gegp1bzXp12nu/mt",
                "cFoZWy6IrBUJ6hcoItGlX2aep17Y2k50pANCsm/HUHqWCL19gqZ1lrgssYcYzfBU6+93mytsyn/r",
                "37jMyvgu5i8XDxqLpVynhORgEf1cm1W5S/SOB2pn/gYzHHrAJAHPERuj0YomVkQYsMyO9gqXsc1s",
                "OQnTpHbmp8d8+iZJk3I56nLm8y+Ek+s0hJ+650juhzQHZRy2TQNHOCg3nK3mslNIffH4IIg5YyMh",
                "Vlkw8/k87Rz1z9bMNn8xp7m4z1R/oAQky+KmeT+vjZ+RydWuIckpw+kvyPiSFvwtUNA572rLQVqk",
                "NKfU7marJEbJzsCe0ONMBNDPDgj1sdcQVBJNHE+yjv4HCHEjh7lcOvrqdQS5JZPE3YFH1LLhH6WH",
                "Ti/MEkgDwROQpCv9BDnokdnXGGW5ojz4NjBwKz7Pv97WHYC2HKCfU22oinwAVpG7fQYuB4rsN2Yx",
                "ZQzS69H/WLsRYSnTOn3+WN3wT8H7FHviajf/fV6S8rf8Id3HEp8MjnJuwFUseCLrzfUlNw1cxbA8",
                "EPa6AsZ8fh03hwASAAA=")),
            4608L,
            PupContainerVerdict.TableOpaque,
            7.954,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "49b4ee8fb8b8bf298e246a70928d433ccd5b5f3661dba8c21a01e192d9d8a220",
            "49b4ee8fb8b8bf298e246a70928d433ccd5b5f3661dba8c21a01e192d9d8a220",
            PupIntegrityState.Match),
        new(
            "overlap_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3KMQ4AEBAF0bWV2knEDah17n8XEjRCodGYl2z2F1NyCkY6befHFid7M7bL10Ov",
                "lz2eigAA4DsJAAB8pwKpOuw+ABIAAA==")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            1.388,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "f39cfc8bbfba52141c5b2aaf4962bbcdba29c2712945aedc3d0393a7b86c8031",
            "f39cfc8bbfba52141c5b2aaf4962bbcdba29c2712945aedc3d0393a7b86c8031",
            PupIntegrityState.Match),
        new(
            "bad_flags_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3KsQ2AIBRF0S8TECcxbAA1nfvvQojaEBfQnNPcV7yzt7LFZfa4d+zx7jnnpWkp",
                "n1ABAACA3xvOedxJABIAAA==")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            0.485,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "48c0aef106d198df69a240565c2a19d88d616a76c3dd87c742f8a63255aa60fd",
            "48c0aef106d198df69a240565c2a19d88d616a76c3dd87c742f8a63255aa60fd",
            PupIntegrityState.Match),
        new(
            "bad_header_size_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3KsQ2AIBRF0a8TGKewdgOs6dh/F0KEhriA5JzmvuKV/NxbvFqvvuOMb+N8TN2D",
                "H0oAAADA8ip6X+P8ABIAAA==")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            0.483,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "c0f24291ec26b4e3b5f66567cf65685f18bd2c74f896fe2aa39435e62da4703b",
            "c0f24291ec26b4e3b5f66567cf65685f18bd2c74f896fe2aa39435e62da4703b",
            PupIntegrityState.Match),
        new(
            "shrinks_on_decompress_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3KsQmAMABE0YsThEwibpDUdu6/i4haCC6gvNf8K25bx1JyOjpfOy3v7nN9JJnC",
                "B3UAAADg93ZNI8lvABIAAA==")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            0.483,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "e83ab57550126be076af959896f2622171ef625ac253f0134265685281b1efa8",
            "e83ab57550126be076af959896f2622171ef625ac253f0134265685281b1efa8",
            PupIntegrityState.Match),
        new(
            "zero_version_2026",
            Blob(
                string.Concat(
                "H4sIAAAAAAACA+3HwQ2AIBREwQ8VECsxdABnbvbfixzwYmhAM5NsXvYavcaS5s7nHLGXVsurOfig",
                "BgAAAPzeDdCDXckAEgAA")),
            4608L,
            PupContainerVerdict.TableUnreadable,
            0.483,
            4560,
            Array.Empty<string>(),
            null,
            null,
            Array.Empty<PupTableEntry>(),
            null,
            "04860091e92d4b9655435d2723584cdd2a97ca53c0eda0362e4cf6f38cacfaa1",
            "04860091e92d4b9655435d2723584cdd2a97ca53c0eda0362e4cf6f38cacfaa1",
            PupIntegrityState.Match),
    };

    /// <summary>
    /// Entropy formatted the way the Python report prints it. Both sides compare the rounded digits, so
    /// a float-representation difference cannot fail a cross-language check for a reason that has
    /// nothing to do with the verdict.
    /// </summary>
    public static string FormatEntropy(double entropy) =>
        entropy.ToString("0.000", CultureInfo.InvariantCulture);

    /// <summary>Recover a case's bytes from the fixture's base64-of-gzip form.</summary>
    public static byte[] Blob(string encoded)
    {
        using var compressed = new MemoryStream(Convert.FromBase64String(encoded));
        using var decompress = new System.IO.Compression.GZipStream(compressed, System.IO.Compression.CompressionMode.Decompress);
        using var plain = new MemoryStream();
        decompress.CopyTo(plain);
        return plain.ToArray();
    }
}
