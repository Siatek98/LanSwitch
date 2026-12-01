# LanSwitch

[English](README.md)

Jeden odbiornik USB w komputerze z Linuksem obsługuje mysz i klawiaturę. LanSwitch przekazuje ich zdarzenia do wybranego komputera przez stałe połączenie TLS 1.3 w sieci lokalnej. Kursor na każdym komputerze zachowuje swoją pozycję podczas przełączania.

## PC z odbiornikiem CX 2.4G

1. W katalogu aplikacji uruchom w terminalu `bash Start-Linux.sh`. Po pierwszej konfiguracji LanSwitch pojawi się w menu aplikacji.
2. Przy pierwszym uruchomieniu program może poprosić o hasło do sudo. Nadaje użytkownikowi odczyt urządzeń danego odbiornika. Jeśli UFW jest włączony, dopuszcza TCP 24821 z bieżącej podsieci prywatnej do bieżącego adresu PC. Adres i port widać w panelu.
3. Kliknij **Wykryj przycisk DPI**. Naciśnij i puść przycisk dwa razy, z około sekundową przerwą. Po wykryciu panel potwierdzi zapis. Jeśli po dziesięciu sekundach program nie rozpozna dwóch zgodnych zdarzeń, powtórz próbę z bocznym przyciskiem albo użyj **Scroll Lock**. Lokalna aplikacja może również odebrać naciśnięcie bocznego przycisku, gdy sterowanie jest na PC.
4. Zostaw panel otwarty. Przycisk **Paruj komputer** pokaże ośmiocyfrowy kod ważny pięć minut. Przy pierwszym uruchomieniu kod pojawia się automatycznie.

## Laptop Windows

1. Rozpakuj ZIP i uruchom **LanSwitch-Windows.exe**. To samodzielny klient dla Windows x64. Pozostaw jego okno otwarte.
2. Klient zbudowany z `build.env` ma wpisany adres PC i odcisk jego certyfikatu. Bez nich uruchom go z opcjami `-server ADRES:24821 -pin ODCISK_SHA256`. Jeśli adres się zmieni, wpisz nowy adres z panelu i naciśnij Enter.
3. Wpisz kod z PC. Kolejne uruchomienia używają zapisanej tożsamości klienta i ostatniego adresu, z którym udało się połączyć.
4. Gdy nazwa laptopa pojawi się na PC, naciśnij przypisany przycisk albo **Scroll Lock**. Drugie naciśnięcie oddaje sterowanie PC. Puść pozostałe klawisze przed przełączeniem.

**Awaryjny powrót** działa po naciśnięciu obu Shiftów i Esc na współdzielonej klawiaturze. Utrata połączenia również zwalnia odbiornik na PC. Panel pokazuje RTT połączenia, czyli czas wymiany komunikatu z klientem, w milisekundach.

Klient Windows steruje zwykłym, odblokowanym pulpitem. Okna o wyższym poziomie uprawnień podlegają ograniczeniom SendInput. [Dokumentacja Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput)

### Podtrzymywanie aktywności (jiggler)

Klient Windows może nie dopuszczać do wygaszenia ekranu i statusu „nieobecny”. Włączasz to w panelu LanSwitch na Linuksie polem **Podtrzymuj aktywność laptopa**. Dotyczy komputera wybranego na liście. PC zapamiętuje ustawienie dla każdego komputera i wysyła je przy każdym połączeniu. Laptop zachowuje ostatnie ustawienie także po rozłączeniu z PC. W trybie tekstowym na PC wpisz `j`. Awaryjnie można też wpisać `j` w oknie klienta na laptopie.

Po włączeniu klient czeka, aż laptop będzie bezczynny przez losowy czas od 20 do 55 sekund. Potem wykonuje krótką serię losowo dobranych czynności: przesunięcie kursora po zakrzywionym torze, przewijanie, „pisanie” i drobne drgnięcia kursora. Tempo, kierunki, odległości i kolejność są za każdym razem inne. Ruchy pozostają na monitorze, na którym aktualnie jest kursor. Pisanie używa klawiszy F13–F24. Windows rejestruje je jako aktywność klawiatury, ale nie wstawiają tekstu do aktywnego okna. Przewijanie działa w oknie pod kursorem. Każde użycie myszy lub klawiatury, lokalnie albo z PC przez LanSwitch, natychmiast przerywa serię. Dodatkowo klient zgłasza systemowi potrzebę włączonego ekranu.

## Logowanie do Windows przy zamkniętej klapie

1. Na Linuksie uruchom ponownie LanSwitch, a potem kliknij **Logowanie Windows (Deskflow)**. Zamiast panelu otworzy się Deskflow. Ten tryb korzysta z portu 24821 i z certyfikatu Twojego PC. Jeżeli poprzedni panel jeszcze jest otwarty, zamknij go przed uruchomieniem nowej wersji. Tryb można też uruchomić w katalogu aplikacji poleceniem `bash Start-Linux.sh --logowanie`.
2. Na laptopie, w odblokowanej sesji, zamknij `LanSwitch-Windows.exe`, rozpakuj paczkę i uruchom **Logowanie-Windows.cmd**. Plik wykrywa standardową instalację Deskflow, a w razie jej braku uruchamia interaktywny instalator przez WinGet. Instalacja usługi na laptopie wymaga zgody administratora. Skrypt zapisuje ustawienia klienta Deskflow na bieżącym koncie i otwiera program. Jeżeli korzystasz z niestandardowej lokalizacji instalacji, ustaw w Deskflow **Client**, **Service**, nazwę **windows-laptop**, adres PC (wyświetlony na Linuksie; skrypt bierze go z argumentu albo z pliku `lanswitch-host.txt`), port **24821** i TLS. Przy zmianie sieci wpisz adres wyświetlony na Linuksie.
3. W Deskflow sprawdź stan klienta i kliknij **Start**, jeżeli jest zatrzymany. Przy pierwszym parowaniu porównaj odciski certyfikatów. Gdy klient będzie połączony, przesuń kursor poza prawą krawędź pulpitu Linuksa. Lewa krawędź laptopa przenosi sterowanie z powrotem. Ten tryb używa krawędzi ekranu. DPI i Scroll Lock pozostają dostępne w zwykłym trybie LanSwitch.
4. Przed zamknięciem klapy przetestuj na zewnętrznym monitorze wybór **Opcje logowania** po zablokowaniu Windows. Laptop musi pozostać włączony. Jeżeli jest już zablokowany i usługa nie była wcześniej skonfigurowana, możesz na czas pierwszego logowania włożyć odbiornik USB do laptopa lub jego stacji dokującej.

Zamknięcie Deskflow przez **File → Quit** zwalnia port. Uruchom LanSwitch z menu, aby wrócić do zwykłego trybu. Zaktualizowany klient LanSwitch utrzymuje połączenie przy chwilowej odmowie przyjęcia wejścia przez Windows i odrzuca zablokowane naciśnięcia.

[Oficjalne wydania Deskflow](https://github.com/deskflow/deskflow/releases) · [Obsługa ekranu logowania przez usługę Windows](https://github.com/deskflow/deskflow/discussions/10051)

## Kolejne komputery

Każdy nowy klient dostaje własny kod parowania. W panelu wybierz komputer z listy i używaj tego samego przycisku do przełączania między nim a PC.

- **Windows x64**. Uruchom ten sam plik EXE na drugim komputerze.
- **Linux x86-64**. Uruchom `./LanSwitch-Linux` w terminalu. Klient potrzebuje zapisu do `/dev/uinput`. Jeśli urządzenie wymaga uprawnienia, na komputerze klienckim użyj `sudo setfacl -m "u:$(id -u):rw" /dev/uinput` i ponownie uruchom klienta jako zwykły użytkownik.
- **macOS**. Dołączony jest kod klienta. Na Macu z Go i narzędziami deweloperskimi Apple w katalogu `client` wykonaj `go build -buildvcs=false -o LanSwitch-Mac .`, następnie `./LanSwitch-Mac`. Do sterowania potrzebne jest uprawnienie Dostępność. Wersja macOS wymaga sprawdzenia na fizycznym Macu.

Jeśli zmieni się certyfikat PC, porównaj pełny odcisk SHA-256 w panelu (najedź na adres) lub w konsoli. Klienta można skierować do wskazanego hosta opcjami `-server ADRES:24821 -pin ODCISK_SHA256`.

## Ponowne uruchomienie

Kliknij **LanSwitch** w menu Linuksa i uruchom EXE na laptopie. Po odłączeniu i ponownym podłączeniu odbiornika, jeśli panel pokazuje brak dostępu, zamknij go i ponownie uruchom **LanSwitch**. Uruchomienie przez `Start-Linux.sh` tymczasowo wstrzymuje usługę `deskflow-kvm.service`, jeżeli była aktywna, i wznawia ją po zamknięciu. Tryb tekstowy uruchomisz przez `bash Start-Linux.sh --console`.

Ustawienia hosta są w `~/.config/lanswitch/settings.json`. Stan nasłuchu, gotowość odbiornika i liczba połączeń są dostępne w `$XDG_RUNTIME_DIR/lanswitch-status.json` podczas pracy serwera. Hasła parowania i prywatne klucze nie są dołączone do archiwum.
